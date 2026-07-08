import discord
import asyncio
import io
import os
import logging
import json
import re
from pathlib import Path
from discord.ext import commands
from webserver import keep_alive

# Crear bot aquí
intents = discord.Intents.default()
intents.message_content = True
intents.guilds = True
intents.members = True
bot = commands.Bot(command_prefix="$", intents=intents)

# Put your bot token here (single place). Replace the string below with your token.
# WARNING: Storing tokens in source code is insecure. Only do this if you understand the risks.
TOKEN = "MTUxNDYxODM5NDIxOTkwNTA5Ng.GMM57N.JD0-718ardR1xiRhugA_83CLFZeHdq0qxYWfD0"

# Optional support role ID for real mentions
# Pon aquí el ID del rol para que el bot haga tag verdadero.
SUPPORT_ROLE_ID = 1515113192509149417

# Archivo de configuración para log channel y nombres de canal de ticket
CONFIG_PATH = Path("bot_config.json")
DEFAULT_TICKET_CHANNELS = {"ticket king", "ticket-king", "ticketking"}

# Logging configuration
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s: %(message)s")

# Config file for storing the log channel id
LOG_CONFIG_PATH = Path("log_config.json")


def load_config():
    try:
        if CONFIG_PATH.exists():
            return json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    except Exception:
        logging.exception("Failed to load config")
    return {}


def save_config(config):
    try:
        CONFIG_PATH.write_text(json.dumps(config, indent=2), encoding="utf-8")
    except Exception:
        logging.exception("Failed to save config")


def set_support_role_id(role_id):
    config = load_config()
    config["support_role_id"] = str(role_id)
    save_config(config)


def get_support_role(guild):
    config = load_config()
    role_id = config.get("support_role_id") or SUPPORT_ROLE_ID
    if role_id:
        try:
            role = guild.get_role(int(role_id))
        except Exception:
            role = None
        if role:
            return role
    return discord.utils.get(guild.roles, name="Soporte")


def get_ticket_channel_names():
    config = load_config()
    names = config.get("ticket_channel_names")
    if isinstance(names, list):
        return {n.lower() for n in names if isinstance(n, str)}
    return DEFAULT_TICKET_CHANNELS


def add_ticket_channel_name(name):
    config = load_config()
    names = set(get_ticket_channel_names())
    names.add(name.lower())
    config["ticket_channel_names"] = list(names)
    save_config(config)
    return names


def build_ticket_embed(member):
    embed = discord.Embed(
        title="¡Te damos la bienvenida!",
        description="Selecciona una categoría para abrir un ticket y recibir ayuda.",
        color=0x5865F2,
    )
    if member.guild.icon is not None:
        embed.set_thumbnail(url=member.guild.icon.url)
    embed.add_field(
        name="¿Qué necesitas?",
        value=(
            "• **Soporte**: Para ayuda general.\n"
            "• **Partner / Promo**: Partner solo para proyectos con más de +100 miembros.\n"
            "• **Comprar algo**: Para comprar algo de la tienda.\n"
            "• **Para pedir un Highlights**: Para comprar un Highlights"
        ),
        inline=False,
    )
    embed.set_footer(text="by asieriñooo / ʟᴇɢɪᴛ.CFG")
    return embed


def sanitize_channel_name(value: str) -> str:
    normalized = value.lower().strip()
    normalized = re.sub(r"\s+", "-", normalized)
    normalized = re.sub(r"[^a-z0-9-_]", "", normalized)
    return normalized


async def create_ticket_channel(guild, member, category=None):
    nombre_canal = f"ticket-{sanitize_channel_name(member.name)}"
    existente = discord.utils.get(guild.channels, name=nombre_canal)
    if existente:
        return existente

    overwrites = {
        guild.default_role: discord.PermissionOverwrite(view_channel=False),
        member: discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
        ),
    }
    rol_soporte = get_support_role(guild)
    if rol_soporte:
        overwrites[rol_soporte] = discord.PermissionOverwrite(
            view_channel=True,
            send_messages=True,
            read_message_history=True,
        )

    canal = await guild.create_text_channel(
        name=nombre_canal,
        overwrites=overwrites,
        topic=f"Ticket de {member}",
    )

    embed = build_ticket_embed(member)
    if category:
        embed.add_field(name="Categoría", value=category, inline=False)

    await canal.send(f"{member.mention}", embed=embed)
    if rol_soporte:
        await canal.send(rol_soporte.mention, allowed_mentions=discord.AllowedMentions(roles=True))

    await send_log(f"Ticket creado: {canal.name} por {member} ({category or 'sin categoría'})")
    return canal


class TicketCategorySelect(discord.ui.Select):
    def __init__(self):
        options = [
            discord.SelectOption(
                label="Soporte",
                description="Para ayuda general.",
                emoji="🌐",
                value="Soporte",
            ),
            discord.SelectOption(
                label="Partner / Promo",
                description="Partner solo para proyectos con más de +100 miembros.",
                emoji="🤝",
                value="Partner / Promo",
            ),
            discord.SelectOption(
                label="Comprar algo",
                description="Para comprar algo de la tienda.",
                emoji="💰",
                value="Comprar algo",
            ),
            discord.SelectOption(
                label="Para pedir ser staff",
                description="Para postular para ser staff.",
                emoji="🧑‍🎓",
                value="Para pedir ser staff",
            ),
        ]
        super().__init__(
            placeholder="Haz una selección",
            min_values=1,
            max_values=1,
            options=options,
        )

    async def callback(self, interaction: discord.Interaction):
        try:
            category = self.values[0]
            guild = interaction.guild
            member = interaction.user
            if guild is None or member is None or member.bot:
                await interaction.response.send_message(
                    "No se pudo crear el ticket. Intenta de nuevo.", ephemeral=True
                )
                return

            existente = discord.utils.get(guild.channels, name=f"ticket-{sanitize_channel_name(member.name)}")
            if existente:
                await interaction.response.send_message(
                    f"Ya tienes un ticket abierto: {existente.mention}", ephemeral=True
                )
                return

            canal = await create_ticket_channel(guild, member, category)
            await interaction.response.send_message(
                f"Ticket creado: {canal.mention}", ephemeral=True
            )
        except Exception as exc:
            logging.exception("Error en TicketCategorySelect callback")
            try:
                await interaction.response.send_message(
                    "Error al crear el ticket. Contacta con soporte.", ephemeral=True
                )
            except Exception:
                pass


class TicketPanelView(discord.ui.View):
    def __init__(self):
        super().__init__(timeout=None)
        self.add_item(TicketCategorySelect())


def load_log_channel_id():
    try:
        if LOG_CONFIG_PATH.exists():
            data = json.loads(LOG_CONFIG_PATH.read_text(encoding="utf-8"))
            return data.get("log_channel_id")
    except Exception:
        logging.exception("Failed to load log config")
    return None


def save_log_channel_id(channel_id: str):
    try:
        LOG_CONFIG_PATH.write_text(json.dumps({"log_channel_id": str(channel_id)}), encoding="utf-8")
    except Exception:
        logging.exception("Failed to save log config")


async def send_log(content: str):
    try:
        cid = load_log_channel_id()
        if not cid:
            return
        channel = bot.get_channel(int(cid))
        if channel:
            await channel.send(content)
    except Exception:
        logging.exception("Failed to send log message")

intents = discord.Intents.default()
intents.message_content = True
intents.reactions = True
intents.members = True
intents.guilds = True

bot = commands.Bot(command_prefix="$", intents=intents)

@bot.event
async def on_ready():
    print(f"Bot conectado como {bot.user}")

@bot.event
async def on_message(message):
    if message.author.bot:
        return

    contenido = message.content.lower()

    palabras_ayuda = [
        "ayuda",
        "como hago",
        "cómo hago",
        "qué hago",
        "que hago",
        "no sé",
        "no se",
    ]

    if any(p in contenido for p in palabras_ayuda):
        # Solo crear ticket automáticamente en canales permitidos
        ticket_channels = get_ticket_channel_names()
        if message.channel.name.lower() not in ticket_channels:
            await bot.process_commands(message)
            return

        await message.channel.send("Estoy abriendo un ticket para ayudarte...", delete_after=5)

        # Crear ticket automáticamente (similar al comando $ticket)
        try:
            guild = message.guild
            if guild is None:
                await bot.process_commands(message)
                return

            existente = discord.utils.get(
                guild.channels, name=f"ticket-{sanitize_channel_name(message.author.name)}"
            )
            if existente:
                await message.channel.send(f"Ya tienes un ticket abierto: {existente.mention}", delete_after=5)
                await message.delete(delay=5)
                await bot.process_commands(message)
                return

            canal = await create_ticket_channel(guild, message.author)
            await message.channel.send(f"Ticket creado: {canal.mention}", delete_after=5)
            await send_log(f"Ticket creado: {canal.name} por {message.author}")
            await message.delete(delay=5)
        except Exception as e:
            logging.exception("Error al crear ticket automático")
            await send_log(f"Error al crear ticket automático: {e}")

    await bot.process_commands(message)


@bot.command()
@commands.has_guild_permissions(manage_guild=True)
async def ticketpanel(ctx, channel: discord.TextChannel = None):
    if channel is None:
        channel = ctx.channel
    embed = discord.Embed(
        title="¡Te damos la bienvenida!",
        description="Selecciona una categoría para abrir un ticket.",
        color=0x5865F2,
    )
    embed.add_field(
        name="Elige una opción",
        value="Haz clic en el menú desplegable para crear tu ticket.",
        inline=False,
    )
    embed.set_footer(text="by asieriñooo / ʟᴇɢɪᴛ.CFG")
    view = TicketPanelView()
    await channel.send(embed=embed, view=view)
    await ctx.send(f"Panel de ticket creado en {channel.mention}")


@bot.command()
@commands.has_guild_permissions(manage_guild=True)
async def setticketchannel(ctx, *, channel_name: str):
    """Agregar un nombre de canal donde se puede crear ticket automáticamente."""
    try:
        names = add_ticket_channel_name(channel_name)
        await ctx.send(f"Canal de ticket agregado: {channel_name}\nNombres actuales: {', '.join(sorted(names))}")
    except Exception:
        logging.exception("Error setting ticket channel name")
        await ctx.send("Error al agregar el nombre del canal de ticket.")


@bot.command()
@commands.has_guild_permissions(manage_guild=True)
async def setstaffrole(ctx, role: discord.Role):
    """Establece el rol que puede ver tickets y cerrarlos."""
    try:
        set_support_role_id(role.id)
        await ctx.send(f"Rol de staff establecido en {role.mention}")
    except Exception:
        logging.exception("Error setting support role")
        await ctx.send("Error al establecer el rol de staff.")


def is_ticket_staff():
    async def predicate(ctx):
        if ctx.guild is None:
            return False
        role = get_support_role(ctx.guild)
        return role is not None and role in ctx.author.roles
    return commands.check(predicate)


@bot.command()
async def ticket(ctx):
    try:
        guild = ctx.guild
        if guild is None:
            return

        nombre_canal = f"ticket-{ctx.author.name}"

        existente = discord.utils.get(
            guild.channels, name=f"ticket-{sanitize_channel_name(ctx.author.name)}"
        )
        if existente:
            await ctx.send(f"Ya tienes un ticket abierto: {existente.mention}")
            return

        canal = await create_ticket_channel(guild, ctx.author)
        await ctx.send(f"Ticket creado: {canal.mention}", delete_after=10)

    except Exception as e:
        logging.exception("Error al crear ticket con comando")
        await send_log(f"Error al crear ticket con comando: {e}")
        await ctx.send("Ha ocurrido un error al crear el ticket.")


@bot.command()
async def cerrar(ctx):
    if not ctx.channel.name.startswith("ticket-"):
        await ctx.send("Este comando solo se puede usar dentro de un ticket.")
        return

    rol_soporte = get_support_role(ctx.guild)
    if rol_soporte is None or rol_soporte not in ctx.author.roles:
        await ctx.send("Solo el staff puede cerrar este ticket.")
        return

    await ctx.send("Cerrando ticket en 5 segundos...")
    await asyncio.sleep(5)

    # Recopilar mensajes del canal para crear un transcript
    try:
        messages = [m async for m in ctx.channel.history(limit=None, oldest_first=True)]
        lines = []
        for m in messages:
            ts = m.created_at.isoformat() if m.created_at else ""
            author = f"{m.author} ({m.author.id})"
            content = m.content or ""
            attachments = ""
            if m.attachments:
                att_urls = [a.url for a in m.attachments]
                attachments = "\nAttachments: " + ", ".join(att_urls)
            lines.append(f"[{ts}] {author}: {content}{attachments}")

        transcript = "\n".join(lines)

        # Determinar destinatarios: todos los autores que no sean bots + miembros del rol Soporte
        recipients = set()
        for m in messages:
            if not m.author.bot:
                recipients.add(m.author)

        rol_soporte = discord.utils.get(ctx.guild.roles, name="Soporte")
        if rol_soporte:
            for miembro in rol_soporte.members:
                if not miembro.bot:
                    recipients.add(miembro)

        # Enviar transcript por DM como archivo siempre
        owner_name = ctx.channel.name.removeprefix("ticket-") if ctx.channel.name.startswith("ticket-") else ctx.channel.name
        safe_owner = "".join(ch if ch.isalnum() or ch in (" ", "_", "-") else "_" for ch in owner_name).strip()
        file_name = f"1. Transcript del ticket de {safe_owner}.txt"
        file_content = f"Transcript del ticket {ctx.channel.name}\nUsuario: {owner_name}\n\n{transcript}"
        for user in recipients:
            try:
                b = io.BytesIO(file_content.encode("utf-8"))
                b.seek(0)
                file = discord.File(b, filename=file_name)
                await user.send(file=file)
            except Exception:
                continue
    except Exception:
        logging.exception("Error creando transcript del ticket")

    await send_log(f"Ticket cerrado: {ctx.channel.name} por {ctx.author}")
    await ctx.channel.delete()


@bot.command()
async def gif(ctx):
    embed = discord.Embed(title="GIF")
    embed.set_image(url="https://tenor.com/cGlkFknrIL7.gif")
    embed.set_footer(text="by asieriñooo / legit.cfg")
    await ctx.send(embed=embed)


@bot.command()
@commands.has_guild_permissions(manage_guild=True)
async def setlog(ctx, channel_id: str = None):
    """Set the channel to send logs to. If no channel id is provided, ask the user for it."""
    try:
        if channel_id is None:
            await ctx.send("Envía el ID del canal de logs en 30 segundos (o menciona el canal).")

            def check(m):
                return m.author == ctx.author and m.channel == ctx.channel

            try:
                resp = await bot.wait_for("message", timeout=30.0, check=check)
                channel_id = resp.content.strip()
            except asyncio.TimeoutError:
                await ctx.send("Tiempo de espera agotado. Usa `$setlog <channel_id>`.")
                return

        # Accept mentions like <#123456>
        if channel_id.startswith("<#") and channel_id.endswith(">"):
            channel_id = channel_id[2:-1]

        channel = ctx.guild.get_channel(int(channel_id))
        if not channel:
            await ctx.send("Canal no encontrado en este servidor.")
            return

        save_log_channel_id(str(channel.id))
        await ctx.send(f"Canal de logs establecido en {channel.mention}")
        await send_log(f"Canal de logs establecido en {channel.mention} por {ctx.author}")
    except Exception:
        logging.exception("Error setting log channel")
        await ctx.send("Error al establecer canal de logs.")

@bot.event
async def on_ready():
    print(f"✅ Bot conectado como {bot.user}")
    print(f"Bot ID: {bot.user.id}")

if __name__ == "__main__":
    print("🚀 Iniciando servidor web...")
    keep_alive()
    print("🤖 Iniciando bot con comandos: $ayuda, $ticketpanel")
    bot.run(TOKEN)


