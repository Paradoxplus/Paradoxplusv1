"""Owner-only full backup and guarded restore for persistent bot state."""
from __future__ import annotations

import io
import json
import logging
import os
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath

import discord
from discord.ext import commands

log = logging.getLogger("paradoxplus.backup")
MAX_BACKUP_BYTES = 24 * 1024 * 1024
MANIFEST = "paradoxplus-backup/manifest.json"
CONFIG = "paradoxplus-backup/guild-config.json"
POSTGRES = "paradoxplus-backup/postgresql.json"


class Backup(commands.Cog):
    def __init__(self, bot: commands.Bot) -> None:
        self.bot = bot

    def is_owner(self, ctx: commands.Context) -> bool:
        return bool(self.bot.owner_id and ctx.author.id == self.bot.owner_id)

    @commands.hybrid_command(name="backup", description="Create a full Paradoxplus backup archive.")
    @commands.guild_only()
    async def backup(self, ctx: commands.Context) -> None:
        if not self.is_owner(ctx):
            return await ctx.reply("This command is restricted to the bot owner.", mention_author=False)
        await ctx.defer()
        try:
            await self.bot.save_database()
            snapshot = await self.bot.store.export_snapshot()
            config = await self.bot.store.load_state("guild-config")
            if not isinstance(config, dict):
                config = self.bot.database
            files = []
            for path in self.bot.data_dir.rglob("*"):
                if path.is_file() and "backups" not in path.relative_to(self.bot.data_dir).parts:
                    rel = path.relative_to(self.bot.data_dir).as_posix()
                    if rel in {"guild-config.json", "database.json"}:
                        continue
                    files.append((path, rel))
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as archive:
                archive.writestr(MANIFEST, json.dumps({
                    "format": "paradoxplus-full-backup-v1",
                    "createdAt": datetime.now(timezone.utc).isoformat(),
                    "volumeFiles": len(files),
                    "databaseFormat": snapshot.get("format"),
                }, indent=2))
                archive.writestr(CONFIG, json.dumps(config, ensure_ascii=False, indent=2))
                archive.writestr(POSTGRES, json.dumps(snapshot, ensure_ascii=False, indent=2))
                for path, rel in files:
                    archive.write(path, "persistent-volume/" + rel)
            data = buffer.getvalue()
            if len(data) > MAX_BACKUP_BYTES:
                return await ctx.followup.send(
                    f"Backup is {len(data) / 1024 / 1024:.1f} MB, above the 24 MB safe upload limit. "
                    "Use the Railway persistent-volume backup/export for larger files."
                )
            file = discord.File(io.BytesIO(data), filename=f"paradoxplus-backup-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}.zip")
            await ctx.followup.send(
                f"Full backup created. Includes guild configuration, PostgreSQL tables, and {len(files)} persistent-volume file(s).",
                file=file,
            )
        except Exception:
            log.exception("Full backup failed")
            await ctx.followup.send("Backup failed. Check the bot logs; no restore or production data was changed.")

    @commands.hybrid_command(name="restore", description="Restore a full Paradoxplus backup archive.")
    @commands.guild_only()
    async def restore(self, ctx: commands.Context, attachment: discord.Attachment) -> None:
        if not self.is_owner(ctx):
            return await ctx.reply("This command is restricted to the bot owner.", mention_author=False)
        if attachment.size > MAX_BACKUP_BYTES or not attachment.filename.lower().endswith(".zip"):
            return await ctx.reply("Attach a Paradoxplus ZIP backup no larger than 24 MB.", mention_author=False)
        await ctx.defer()
        staging = self.bot.data_dir / ".restore-staging"
        try:
            raw = await attachment.read()
            if len(raw) > MAX_BACKUP_BYTES:
                return await ctx.followup.send("Backup exceeds the safe restore size limit.")
            with zipfile.ZipFile(io.BytesIO(raw), "r") as archive:
                names = archive.namelist()
                if len(names) > 2000:
                    return await ctx.followup.send("Backup contains too many files; restore was stopped.")
                if sum(item.file_size for item in archive.infolist()) > 100 * 1024 * 1024:
                    return await ctx.followup.send("Backup expands beyond the 100 MB safe restore limit.")
                for name in names:
                    item = PurePosixPath(name)
                    if item.is_absolute() or ".." in item.parts or name.startswith("\\"):
                        return await ctx.followup.send("Unsafe path in backup; restore was stopped.")
                manifest = json.loads(archive.read(MANIFEST))
                config = json.loads(archive.read(CONFIG))
                snapshot = json.loads(archive.read(POSTGRES))
                if manifest.get("format") != "paradoxplus-full-backup-v1":
                    return await ctx.followup.send("Unsupported backup format.")
                if not isinstance(config, dict) or not isinstance(config.get("guilds"), dict):
                    return await ctx.followup.send("Backup guild configuration is invalid.")
                if snapshot.get("format") != "paradoxplus-postgresql-json-v1":
                    return await ctx.followup.send("Backup PostgreSQL snapshot is invalid.")
                # Validate every volume path and extract to a fresh staging directory first.
                if staging.exists():
                    import shutil
                    shutil.rmtree(staging)
                staging.mkdir(parents=True, exist_ok=True)
                for name in names:
                    if not name.startswith("persistent-volume/") or name.endswith("/"):
                        continue
                    relative = PurePosixPath(name).relative_to("persistent-volume")
                    if not relative.parts:
                        continue
                    destination = staging.joinpath(*relative.parts)
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    destination.write_bytes(archive.read(name))
            # PostgreSQL import validates allowed tables and runs in a transaction.
            result = await self.bot.store.import_snapshot(snapshot)
            await self.bot.store.save_state("guild-config", config)
            self.bot.database = config
            # Replace only archived volume files; preserve the staged restore and backup directories.
            import shutil
            for source in staging.rglob("*"):
                if source.is_file():
                    relative = source.relative_to(staging)
                    target = self.bot.data_dir / relative
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(source, target)
            await self.bot._write_local_cache()
            await ctx.followup.send(
                f"Restore completed: {result['restored']} PostgreSQL row(s) across {result['tables']} table(s), "
                "guild configuration, and persistent-volume files. Restart the bot to reload every subsystem."
            )
        except (zipfile.BadZipFile, KeyError, ValueError, json.JSONDecodeError) as exc:
            await ctx.followup.send(f"Restore rejected: {str(exc)[:300]}")
        except Exception:
            log.exception("Full restore failed")
            await ctx.followup.send(
                "Restore failed. Check logs and verify the database and volume before restarting. "
                "The database transaction is atomic, but filesystem/config application may need review."
            )
        finally:
            if staging.exists():
                import shutil
                shutil.rmtree(staging, ignore_errors=True)


async def setup(bot: commands.Bot) -> None:
    await bot.add_cog(Backup(bot))
