import "dotenv/config";
import {REST,Routes,SlashCommandBuilder,PermissionFlagsBits,ChannelType} from "discord.js";
if(!process.env.DISCORD_TOKEN||!process.env.CLIENT_ID)throw new Error("DISCORD_TOKEN and CLIENT_ID required");
const command=new SlashCommandBuilder().setName("shield").setDescription("Configure Elixe • Antinuke.")
.addSubcommand(s=>s.setName("status").setDescription("Show protection and permission status."))
.addSubcommand(s=>s.setName("logs").setDescription("Set private alert channel.").addChannelOption(o=>o.setName("channel").setDescription("Staff alert channel").addChannelTypes(ChannelType.GuildText).setRequired(true)))
.addSubcommand(s=>s.setName("trust-add").setDescription("Trust a user.").addUserOption(o=>o.setName("user").setDescription("User").setRequired(true)))
.addSubcommand(s=>s.setName("trust-remove").setDescription("Remove trust.").addUserOption(o=>o.setName("user").setDescription("User").setRequired(true)))
.addSubcommand(s=>s.setName("trust-list").setDescription("List trusted users."))
.addSubcommand(s=>s.setName("threshold").setDescription("Set rapid-action alert threshold.").addIntegerOption(o=>o.setName("count").setDescription("2–10 actions").setMinValue(2).setMaxValue(10).setRequired(true)))
.addSubcommand(s=>s.setName("lockdown").setDescription("Manually restrict sending messages."))
.addSubcommand(s=>s.setName("unlock").setDescription("Release Elixe-managed lockdown."))
.setDefaultMemberPermissions(PermissionFlagsBits.ManageGuild).toJSON();
const rest=new REST({version:"10"}).setToken(process.env.DISCORD_TOKEN);
await rest.put(Routes.applicationCommands(process.env.CLIENT_ID),{body:[command]});
console.log("Elixe • Antinuke commands deployed.");
