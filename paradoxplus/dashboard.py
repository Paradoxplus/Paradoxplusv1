"""FastAPI port of the existing single-server rank dashboard API."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path
from typing import Any

import discord
from fastapi import FastAPI, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response


def create_dashboard_app(bot_ref: dict[str, Any], reliability: Any) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    password = os.getenv("DASHBOARD_PASSWORD", "")
    secret = os.getenv("DASHBOARD_SESSION_SECRET", "")
    guild_id = os.getenv("DASHBOARD_GUILD_ID", "")
    attempts: dict[str, tuple[int, float]] = {}
    html_path = Path(__file__).resolve().parent.parent / "dashboard" / "index.html"

    def json_error(status: int, message: str) -> JSONResponse:
        return JSONResponse({"error": message}, status_code=status, headers={"Cache-Control": "no-store"})

    def session_token(expires: int) -> str:
        payload = json.dumps({"admin": True, "expiresAt": expires}, separators=(",", ":")).encode()
        import base64
        encoded = base64.urlsafe_b64encode(payload).decode().rstrip("=")
        signature = hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).hexdigest()
        return encoded + "." + signature

    def valid_session(request: Request) -> bool:
        if not secret:
            return False
        token = request.cookies.get("pp_admin", "")
        try:
            encoded, signature = token.split(".", 1)
            expected = hmac.new(secret.encode(), encoded.encode(), hashlib.sha256).hexdigest()
            if not hmac.compare_digest(signature, expected):
                return False
            import base64
            payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
            return payload.get("admin") is True and int(payload.get("expiresAt", 0)) > int(time.time() * 1000)
        except Exception:
            return False

    def origin_ok(request: Request) -> bool:
        origin = request.headers.get("origin")
        host = request.headers.get("host")
        if not origin or not host:
            return True
        from urllib.parse import urlparse
        return urlparse(origin).netloc == host

    def current_guild() -> discord.Guild | None:
        bot = bot_ref.get("bot")
        return bot.get_guild(int(guild_id)) if bot and guild_id.isdigit() else None

    def config_for(bot: Any) -> dict[str, Any]:
        guilds = bot.database.setdefault("guilds", {})
        config = guilds.setdefault(guild_id, {"ranks": [], "logChannelId": None, "announceChannelId": None, "history": []})
        for key in ("ranks", "history", "ignoredRoleIds"):
            if not isinstance(config.get(key), list):
                config[key] = []
        if not isinstance(config.get("pulse"), dict):
            config["pulse"] = {"days": {}}
        if not isinstance(config["pulse"].get("days"), dict):
            config["pulse"]["days"] = {}
        return config

    @app.middleware("http")
    async def security_headers(request: Request, call_next: Any) -> Response:
        if request.url.path.startswith("/api/") and not valid_session(request):
            return json_error(401, "Enter the dashboard password to continue.")
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and not origin_ok(request):
            return json_error(403, "Invalid request origin.")
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-store")
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        return response

    @app.get("/healthz")
    async def healthz() -> JSONResponse:
        status = await reliability()
        healthy = status.get("database") == "Online" and (status.get("gateway") == "Online" or status.get("lease") == "Standby")
        return JSONResponse({"ok": healthy, **status}, status_code=200 if healthy else 503)

    @app.get("/", response_class=HTMLResponse)
    @app.get("/index.html", response_class=HTMLResponse)
    async def homepage() -> Response:
        if not html_path.exists():
            return HTMLResponse("Dashboard assets are missing.", status_code=503)
        return HTMLResponse(html_path.read_text("utf-8"), headers={"Cache-Control": "no-store"})

    @app.post("/auth/login")
    async def login(request: Request) -> Response:
        if not password or len(password) < 16 or len(secret) < 32 or not guild_id.isdigit():
            return json_error(503, "Dashboard is not configured securely.")
        ip = request.client.host if request.client else "unknown"
        now = time.time()
        count, until = attempts.get(ip, (0, now + 600))
        if until < now:
            count, until = 0, now + 600
        if count >= 8:
            return json_error(429, "Too many attempts. Wait 10 minutes.")
        try:
            data = await request.json()
        except Exception:
            return json_error(400, "Invalid JSON")
        supplied = data.get("password", "") if isinstance(data, dict) else ""
        if not isinstance(supplied, str) or not hmac.compare_digest(supplied, password):
            attempts[ip] = (count + 1, until)
            return json_error(401, "Incorrect dashboard password.")
        attempts.pop(ip, None)
        response = JSONResponse({"ok": True})
        response.set_cookie("pp_admin", session_token(int((now + 43200) * 1000)),
                            max_age=43200, httponly=True, secure=True, samesite="strict", path="/")
        return response

    @app.post("/auth/logout")
    async def logout() -> Response:
        response = Response("ok")
        response.delete_cookie("pp_admin", path="/", secure=True, httponly=True, samesite="strict")
        return response

    @app.get("/api/me")
    async def me() -> Response:
        guild = current_guild()
        if guild is None:
            return json_error(503, "Bot is not connected to DASHBOARD_GUILD_ID. Check the server ID.")
        return JSONResponse({"guild": {"id": str(guild.id), "name": guild.name,
                                       "icon": str(guild.icon.url) if guild.icon else None}})

    @app.get("/api/guild/{requested_id}")
    async def get_guild(requested_id: str) -> Response:
        if requested_id != guild_id:
            return json_error(404, "This dashboard is restricted to its configured server.")
        bot = bot_ref.get("bot")
        guild = current_guild()
        if bot is None or guild is None:
            return json_error(503, "Bot is not connected to DASHBOARD_GUILD_ID. Check the server ID.")
        config = config_for(bot)
        try:
            await guild.fetch_roles()
            members = [member async for member in guild.fetch_members(limit=None)]
        except (discord.Forbidden, discord.HTTPException):
            members = list(guild.members)
        roles = {role.id: role for role in guild.roles}
        def role_info(role: discord.Role) -> dict[str, Any]:
            return {"id": str(role.id), "name": role.name, "position": role.position,
                    "color": role.colour.value, "managed": role.managed,
                    "editable": role < guild.me.top_role if guild.me else False}
        ranks = [role_info(roles[int(item["id"])]) for item in config["ranks"]
                 if isinstance(item, dict) and str(item.get("id", "")).isdigit() and int(item["id"]) in roles]
        ignored = [role_info(roles[int(item)]) for item in config["ignoredRoleIds"]
                   if str(item).isdigit() and int(item) in roles]
        available = [role_info(role) for role in sorted(guild.roles, key=lambda r: r.position)
                     if role.id != guild.id and not role.managed]
        channels = [{"id": str(channel.id), "name": channel.name} for channel in guild.text_channels]
        rank_counts = [{"id": item["id"], "name": roles[int(item["id"])].name if int(item["id"]) in roles else "Deleted role",
                        "count": sum(1 for member in members if int(item["id"]) in {r.id for r in member.roles})}
                       for item in config["ranks"] if isinstance(item, dict) and str(item.get("id", "")).isdigit()]
        ranked = []
        for member in members:
            member_ranks = [item for item in config["ranks"] if isinstance(item, dict)
                            and str(item.get("id", "")).isdigit() and int(item["id"]) in {r.id for r in member.roles}]
            if member_ranks:
                top = max(member_ranks, key=lambda item: int(item.get("position", 0)))
                ranked.append((member, top))
        ranked.sort(key=lambda pair: (-int(pair[1].get("position", 0)), pair[0].display_name.casefold()))
        leaderboard = [{"position": i + 1, "id": str(member.id), "name": member.display_name,
                        "avatar": member.display_avatar.with_size(64).url,
                        "rankName": roles[int(rank["id"])].name if int(rank["id"]) in roles else "Rank"}
                       for i, (member, rank) in enumerate(ranked[:10])]
        activity = []
        for item in config["history"][:12]:
            old = item.get("oldRankId")
            new = item.get("newRankId")
            activity.append({"timestamp": item.get("timestamp"), "memberId": item.get("memberId"),
                             "actorId": item.get("actorId"), "action": item.get("action"),
                             "oldRankName": roles[int(old)].name if str(old).isdigit() and int(old) in roles else ("Unranked" if not old else "Deleted role"),
                             "newRankName": roles[int(new)].name if str(new).isdigit() and int(new) in roles else ("Unranked" if not new else "Deleted role"),
                             "reason": item.get("reason", "")})
        pulse_days = [{"date": date, "messages": value.get("messages", 0), "joins": value.get("joins", 0),
                       "leaves": value.get("leaves", 0), "active": len(value.get("activeIds", []))}
                      for date, value in sorted(config["pulse"]["days"].items())[-7:]]
        totals = {"messages": sum(x["messages"] for x in pulse_days),
                  "joins": sum(x["joins"] for x in pulse_days), "leaves": sum(x["leaves"] for x in pulse_days)}
        rel = await reliability()
        return JSONResponse({"guild": {"id": str(guild.id), "name": guild.name,
                                        "icon": str(guild.icon.url) if guild.icon else None},
            "reliability": rel, "stats": {"members": len(members), "rankedMembers": len(ranked),
            "rankCount": len(config["ranks"]), "botPing": round(bot.latency * 1000) if bot.latency >= 0 else -1},
            "pulse": {"days": pulse_days, "totals": totals}, "rankCounts": rank_counts,
            "leaderboard": leaderboard, "activity": activity, "ranks": ranks, "ignored": ignored,
            "available": available, "channels": channels, "logChannelId": config.get("logChannelId") or "",
            "announceChannelId": config.get("announceChannelId") or "", "botReady": bot.is_ready()})

    @app.post("/api/guild/{requested_id}/roles")
    async def update_roles(requested_id: str, request: Request) -> Response:
        if requested_id != guild_id:
            return json_error(404, "This dashboard is restricted to its configured server.")
        bot = bot_ref.get("bot")
        guild = current_guild()
        if bot is None or guild is None or guild.me is None:
            return json_error(503, "Bot is not connected to the configured server.")
        config = config_for(bot)
        try:
            data = await request.json()
        except Exception:
            return json_error(400, "Invalid JSON")
        action = data.get("action")
        bulk = action in {"addMany", "ignoreMany"}
        ids = list(dict.fromkeys(str(x) for x in data.get("roleIds", []))) if bulk and isinstance(data.get("roleIds"), list) else []
        if bulk:
            if not ids or len(ids) > 100:
                return json_error(400, "Select between 1 and 100 roles.")
            selected = [guild.get_role(int(x)) if x.isdigit() else None for x in ids]
            if any(role is None or role.id == guild.id or role.managed for role in selected):
                return json_error(400, "One or more selected roles are invalid.")
            if action == "addMany":
                if any(role >= guild.me.top_role or not role.is_assignable() for role in selected):
                    return json_error(400, "Move the bot's role above every selected rank first.")
                position = max(1, min(100, int(data.get("position") or len(config["ranks"]) + 1)))
                for role in selected:
                    config["ranks"] = [r for r in config["ranks"] if str(r.get("id")) != str(role.id)]
                    config["ranks"].insert(min(position - 1, len(config["ranks"])), {"id": str(role.id), "position": position})
                    config["ignoredRoleIds"] = [x for x in config["ignoredRoleIds"] if str(x) != str(role.id)]
                    position += 1
                config["ranks"] = [{"id": str(r["id"]), "position": i + 1} for i, r in enumerate(config["ranks"])]
            else:
                for role in selected:
                    config["ranks"] = [r for r in config["ranks"] if str(r.get("id")) != str(role.id)]
                    if str(role.id) not in [str(x) for x in config["ignoredRoleIds"]]:
                        config["ignoredRoleIds"].append(str(role.id))
                config["ranks"] = [{"id": str(r["id"]), "position": i + 1} for i, r in enumerate(config["ranks"])]
        else:
            role_id = str(data.get("roleId", ""))
            role = guild.get_role(int(role_id)) if role_id.isdigit() else None
            if role is None or role.id == guild.id or role.managed:
                return json_error(400, "Choose a normal server role.")
            if action == "add":
                if role >= guild.me.top_role or not role.is_assignable():
                    return json_error(400, "Move the bot's role above this role first.")
                position = max(1, min(100, int(data.get("position") or len(config["ranks"]) + 1)))
                config["ranks"] = [r for r in config["ranks"] if str(r.get("id")) != role_id]
                config["ranks"].insert(min(position - 1, len(config["ranks"])), {"id": role_id, "position": position})
                config["ranks"] = [{"id": str(r["id"]), "position": i + 1} for i, r in enumerate(config["ranks"])]
                config["ignoredRoleIds"] = [x for x in config["ignoredRoleIds"] if str(x) != role_id]
            elif action == "remove":
                config["ranks"] = [r for r in config["ranks"] if str(r.get("id")) != role_id]
            elif action == "move":
                source = next((i for i, r in enumerate(config["ranks"]) if str(r.get("id")) == role_id), -1)
                if source < 0:
                    return json_error(404, "Rank not found.")
                item = config["ranks"].pop(source)
                target = max(0, min(len(config["ranks"]), int(data.get("position", 1)) - 1))
                config["ranks"].insert(target, item)
            elif action == "ignore":
                config["ranks"] = [r for r in config["ranks"] if str(r.get("id")) != role_id]
                if role_id not in [str(x) for x in config["ignoredRoleIds"]]:
                    config["ignoredRoleIds"].append(role_id)
            elif action == "unignore":
                config["ignoredRoleIds"] = [x for x in config["ignoredRoleIds"] if str(x) != role_id]
            else:
                return json_error(400, "Unknown role action.")
            config["ranks"] = [{"id": str(r["id"]), "position": i + 1} for i, r in enumerate(config["ranks"])]
        await bot.save_database()
        return JSONResponse({"ok": True})

    @app.post("/api/guild/{requested_id}/settings")
    async def update_settings(requested_id: str, request: Request) -> Response:
        if requested_id != guild_id:
            return json_error(404, "This dashboard is restricted to its configured server.")
        bot = bot_ref.get("bot")
        guild = current_guild()
        if bot is None or guild is None:
            return json_error(503, "Bot is not connected to the configured server.")
        try:
            data = await request.json()
        except Exception:
            return json_error(400, "Invalid JSON")
        config = config_for(bot)
        for key in ("logChannelId", "announceChannelId"):
            value = data.get(key) or None
            if value and (not str(value).isdigit() or not isinstance(guild.get_channel(int(value)), discord.TextChannel)):
                return json_error(400, "Choose a valid text channel.")
            config[key] = str(value) if value else None
        await bot.save_database()
        return JSONResponse({"ok": True})

    return app
