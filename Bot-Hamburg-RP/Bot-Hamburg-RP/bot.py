import discord
from discord.ext import commands
from discord import app_commands
import os
from datetime import datetime, timedelta
import asyncio
from openai import OpenAI

# Replit AI client
client = OpenAI(
    base_url=os.environ.get("AI_INTEGRATIONS_OPENAI_BASE_URL"),
    api_key=os.environ.get("AI_INTEGRATIONS_OPENAI_API_KEY")
)

# Intents konfigurieren
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix="/", intents=intents)

# Speichert Konfiguration
welcome_config = {}
mod_app_config = {}
pending_applications = {}
application_timers = {}

# Shift System
shift_config = {}  # {guild_id: {log_channel, online_role, offline_role, vacation_role}}
active_shifts = {}  # {user_id: {start_time, duration_minutes}}
shift_history = {}  # {user_id: [(start, end, duration), ...]}
vacation_requests = {}  # {user_id: {reason, end_date, guild_id}}

class TicketActionView(discord.ui.View):
    def __init__(self, ticket_channel: discord.TextChannel, close_roles: list, log_channel: discord.TextChannel, ping_role: discord.Role, creator_id: int, created_at: datetime):
        super().__init__(timeout=None)
        self.ticket_channel = ticket_channel
        self.close_roles = close_roles
        self.log_channel = log_channel
        self.ping_role = ping_role
        self.creator_id = creator_id
        self.created_at = created_at
    
    @discord.ui.button(label="👥 Hilfe vom Team", style=discord.ButtonStyle.primary)
    async def team_help_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            if not self.ping_role:
                await interaction.response.send_message("❌ Keine Team-Rolle konfiguriert!", ephemeral=True)
                return
            
            # Check if AI is active and disable manually
            if hasattr(bot, 'ai_tickets') and self.ticket_channel.id in bot.ai_tickets:
                del bot.ai_tickets[self.ticket_channel.id]
                
            # Disable the button to prevent double clicks
            button.disabled = True
            await interaction.message.edit(view=self)
            
            await self.ticket_channel.send(f"🚨 {self.ping_role.mention} - Ein Teammitglied wurde manuell angefordert!")
            await interaction.response.send_message("✅ Das Team wurde benachrichtigt. Die KI wurde deaktiviert.", ephemeral=True)
        except Exception as e:
            print(f"Fehler bei Team Hilfe: {e}")

    @discord.ui.button(label="🔒 Ticket schließen", style=discord.ButtonStyle.red)
    async def close_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            has_permission = False
            
            if interaction.user.guild_permissions.administrator:
                has_permission = True
            
            if interaction.user.id == self.creator_id:
                has_permission = True
            
            for role in self.close_roles:
                if role in interaction.user.roles:
                    has_permission = True
                    break
            
            if not has_permission:
                await interaction.response.send_message(
                    "❌ Du hast keine Berechtigung, dieses Ticket zu schließen!",
                    ephemeral=True
                )
                return
            
            await interaction.response.defer()
            
            messages = []
            async for message in self.ticket_channel.history(limit=None, oldest_first=True):
                if message.author != bot.user or not message.embeds:
                    messages.append(f"**{message.author}**: {message.content}")
            
            closed_at = datetime.now()
            duration = closed_at - self.created_at
            hours = duration.seconds // 3600
            minutes = (duration.seconds % 3600) // 60
            
            if self.log_channel:
                log_embed = discord.Embed(
                    title="📋 Ticket Log",
                    color=discord.Color.from_rgb(0, 0, 0),
                    timestamp=datetime.now()
                )
                
                creator = await bot.fetch_user(self.creator_id)
                log_embed.add_field(
                    name="👤 Ticket Informationen",
                    value=f"**Ersteller:** {creator.mention}\n**Erstellt:** <t:{int(self.created_at.timestamp())}:f>\n**Geschlossen:** <t:{int(closed_at.timestamp())}:f>",
                    inline=False
                )
                
                log_embed.add_field(
                    name="⏱️ Dauer",
                    value=f"{duration.days}d {hours}h {minutes}min",
                    inline=False
                )
                
                log_embed.add_field(
                    name="🔐 Geschlossen von",
                    value=f"{interaction.user.mention}",
                    inline=False
                )
                
                if messages:
                    recent_messages = "\n".join(messages[-5:])
                    if len(recent_messages) > 1024:
                        recent_messages = recent_messages[-1020:] + "..."
                    log_embed.add_field(
                        name="💬 Letzte Nachrichten",
                        value=recent_messages if recent_messages else "Keine Nachrichten",
                        inline=False
                    )
                
                await self.log_channel.send(embed=log_embed)
            
            await self.ticket_channel.delete(reason=f"Ticket geschlossen von {interaction.user}")
        except Exception as e:
            print(f"Fehler beim Schließen: {e}")
    
    @discord.ui.button(label="🟠 Ping Team", style=discord.ButtonStyle.primary)
    async def ping_button(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            if not self.ping_role:
                await interaction.response.send_message(
                    "❌ Keine Ping-Rolle konfiguriert!",
                    ephemeral=True
                )
                return
            
            ping_embed = discord.Embed(
                title="🚨 Team benachrichtigt!",
                description=f"{self.ping_role.mention}\n\n⏰ **Hilfe kommt gleich!** Der Support wird sich bald um dein Anliegen kümmern. Danke für deine Geduld!",
                color=discord.Color.from_rgb(255, 165, 0)
            )
            
            await self.ticket_channel.send(embed=ping_embed)
            
            await interaction.response.send_message(
                "✅ Das Team wurde benachrichtigt!",
                ephemeral=True
            )
        except Exception as e:
            print(f"Fehler beim Ping: {e}")

class TicketDropdown(discord.ui.Select):
    def __init__(self, ticket_category: discord.CategoryChannel, allowed_roles: list, close_roles: list, log_channel: discord.TextChannel, ping_role: discord.Role):
        self.ticket_category = ticket_category
        self.allowed_roles = allowed_roles
        self.close_roles = close_roles
        self.log_channel = log_channel
        self.ping_role = ping_role
        options = [
            discord.SelectOption(
                label="Allgemeiner Support", 
                value="general", 
                emoji="💬",
                description="Allgemeine Fragen, Sonstiges"
            ),
            discord.SelectOption(
                label="Partnerschaft", 
                value="partnership", 
                emoji="🤝",
                description="Hier kannst du eine Partnerschaft beantragen"
            ),
            discord.SelectOption(
                label="Team Anliegen", 
                value="team", 
                emoji="👥",
                description="Hier kannst du eine Beschwerde einreichen"
            ),
            discord.SelectOption(
                label="Content Creator", 
                value="creator", 
                emoji="🎬",
                description="Hier kannst du dich als Content Creator bewerben"
            ),
        ]
        super().__init__(placeholder="Wähle eine Kategorie...", options=options, min_values=1, max_values=1)
    
    async def callback(self, interaction: discord.Interaction):
        try:
            category_labels = {
                "general": "Allgemeiner Support",
                "partnership": "Partnerschaft",
                "team": "Team Anliegen",
                "creator": "Content Creator"
            }
            category_short = {
                "general": "general-support",
                "partnership": "partnership",
                "team": "team-anliegen",
                "creator": "content-creator"
            }
            selected_value = self.values[0] if self.values else "general"
            category_name = category_labels.get(selected_value, "Support")
            category_short_name = category_short.get(selected_value, "support")
            
            guild = interaction.guild
            username = interaction.user.name.lower().replace(" ", "-")
            created_at = datetime.now()
            
            channel_name = f"{category_short_name}-{username}"
            
            overwrites = {
                guild.default_role: discord.PermissionOverwrite(view_channel=False),
                interaction.user: discord.PermissionOverwrite(view_channel=True, send_messages=True),
                guild.me: discord.PermissionOverwrite(view_channel=True, send_messages=True),
            }
            
            for role in self.allowed_roles:
                if role:
                    overwrites[role] = discord.PermissionOverwrite(view_channel=True, send_messages=True)
            
            ticket_channel = await guild.create_text_channel(
                channel_name,
                category=self.ticket_category,
                overwrites=overwrites,
                reason=f"Ticket erstellt von {interaction.user} - Kategorie: {category_name}"
            )
            
            combined_embed = discord.Embed(
                title=category_name,
                description="Support Ticket",
                color=discord.Color.from_rgb(0, 0, 0)
            )
            # Use local file upload for the thumbnail
            logo_file = discord.File("attached_assets/Ein_futuristisches_L_1766764075326.png", filename="logo.png")
            combined_embed.set_thumbnail(url="attachment://logo.png")
            
            combined_embed.add_field(
                name="Willkommen!",
                value=f"Hallo {interaction.user.mention}, willkommen in deinem Support-Ticket!\n\n🤖 **KI Support aktiviert.** Schreib einfach dein Anliegen, und ich helfe dir weiter.",
                inline=False
            )
            combined_embed.add_field(
                name="📋 Ticket Informationen",
                value=f"**Erstellt von:** {interaction.user.mention}\n**Kategorie:** {category_name}",
                inline=False
            )
            combined_embed.timestamp = created_at
            
            ticket_view = TicketActionView(ticket_channel, self.close_roles, self.log_channel, self.ping_role, interaction.user.id, created_at)
            await ticket_channel.send(file=logo_file, embed=combined_embed, view=ticket_view)
            
            # Start AI immediately for this channel
            if not hasattr(bot, 'ai_tickets'):
                bot.ai_tickets = {}
            bot.ai_tickets[ticket_channel.id] = {
                "ping_role": self.ping_role,
                "creator_id": interaction.user.id,
                "category": category_name
            }
            
            # AI Initial Greeting
            initial_prompt = f"Hallo! Ich bin der KI-Assistent für Hamburg RP. Du hast ein Ticket in der Kategorie '{category_name}' erstellt. Wie kann ich dir heute helfen?"
            await ticket_channel.send(f"🤖 **KI:** {initial_prompt}")
            
            await interaction.response.send_message(
                f"✅ Dein Ticket wurde erstellt: {ticket_channel.mention}",
                ephemeral=True
            )
        except Exception as e:
            print(f"Fehler beim Erstellen des Tickets: {e}")

class TicketDropdownView(discord.ui.View):
    def __init__(self, ticket_category: discord.CategoryChannel, allowed_roles: list, close_roles: list, log_channel: discord.TextChannel, ping_role: discord.Role):
        super().__init__(timeout=300)
        self.ticket_category = ticket_category
        self.allowed_roles = allowed_roles
        self.close_roles = close_roles
        self.log_channel = log_channel
        self.ping_role = ping_role
        self.add_item(TicketDropdown(ticket_category, allowed_roles, close_roles, log_channel, ping_role))

class ModApplyDropdown(discord.ui.Select):
    def __init__(self, guild_id: int):
        self.guild_id = guild_id
        options = [
            discord.SelectOption(
                label="Moderator Bewerbung",
                value="mod",
                emoji="🛡️",
                description="Bewirbe dich als Moderator"
            ),
        ]
        super().__init__(placeholder="Wähle Bewerbung...", options=options, min_values=1, max_values=1)
    
    async def callback(self, interaction: discord.Interaction):
        try:
            user = interaction.user
            user_id = user.id
            
            if self.guild_id not in mod_app_config:
                await interaction.response.send_message(
                    "❌ Moderator Bewerbung ist nicht konfiguriert!",
                    ephemeral=True
                )
                return
            
            config = mod_app_config[self.guild_id]
            
            if config.get("closed", False):
                await interaction.response.send_message(
                    "❌ Moderator Bewerbungen sind derzeit GESCHLOSSEN!",
                    ephemeral=True
                )
                return
            
            if config.get("deny_role") and config["deny_role"] in user.roles:
                await interaction.response.send_message(
                    "❌ Du darfst dich nicht als Moderator bewerben!",
                    ephemeral=True
                )
                return
            
            if config.get("allowed_role") and config["allowed_role"] not in user.roles:
                await interaction.response.send_message(
                    "❌ Du hast nicht die erforderliche Rolle um dich zu bewerben!",
                    ephemeral=True
                )
                return
            
            # DM senden mit Bestätigung
            dm_embed = discord.Embed(
                title="⏰ Moderator Bewerbung Bestätigung",
                description=f"Hallo {user.mention}!\n\nDu hast 60 Minuten Zeit, um deine Bewerbung zu bestätigen.\nKlick auf den Button unten um fortzufahren.",
                color=discord.Color.from_rgb(0, 0, 0)
            )
            
            class ConfirmView(discord.ui.View):
                def __init__(self, user_id, guild_id):
                    super().__init__(timeout=3600)
                    self.user_id = user_id
                    self.guild_id = guild_id
                
                @discord.ui.button(label="✅ Bestätigen", style=discord.ButtonStyle.green)
                async def confirm(self, interaction: discord.Interaction, button: discord.ui.Button):
                    try:
                        cfg = mod_app_config.get(self.guild_id)
                        if not cfg:
                            return
                        
                        pending_applications[self.user_id] = {
                            "user": interaction.user,
                            "timestamp": datetime.now(),
                            "questions": cfg["questions"],
                            "answers": {},
                            "current_question_index": 0,
                            "criteria": cfg.get("criteria", []),
                            "log_channel": cfg.get("log_channel"),
                            "guild_id": self.guild_id
                        }
                        
                        await interaction.response.send_message(
                            "✅ Bestätigt! Warte auf die erste Frage...",
                            ephemeral=True
                        )
                        
                        # Erste Frage senden
                        await send_next_question(interaction.user, self.user_id)
                    except Exception as e:
                        print(f"Fehler: {e}")
            
            dm_view = ConfirmView(user_id, self.guild_id)
            try:
                await user.send(embed=dm_embed, view=dm_view)
                await interaction.response.send_message(
                    "✅ Bestätigungsnachricht wurde dir per DM gesendet!\n⏰ Du hast 60 Minuten Zeit.",
                    ephemeral=True
                )
            except discord.Forbidden:
                await interaction.response.send_message(
                    "❌ Ich kann dir keine DM senden. Bitte überprüfe deine Datenschutzeinstellungen!",
                    ephemeral=True
                )
        except Exception as e:
            print(f"Fehler: {e}")

class ModApplyDropdownView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=300)
        self.add_item(ModApplyDropdown(guild_id))

async def send_next_question(user: discord.User, user_id: int):
    """Sendet die nächste Frage per DM"""
    try:
        if user_id not in pending_applications:
            return
        
        app_data = pending_applications[user_id]
        questions = app_data["questions"]
        current_idx = app_data["current_question_index"]
        
        if current_idx >= len(questions):
            # Alle Fragen beantwortet - Zusammenfassung senden
            await send_application_summary(user, user_id)
            return
        
        question = questions[current_idx]
        
        question_embed = discord.Embed(
            title=f"Frage {current_idx + 1} von {len(questions)}",
            description=question,
            color=discord.Color.from_rgb(0, 0, 0)
        )
        
        await user.send(embed=question_embed)
    except Exception as e:
        print(f"Fehler beim Senden der Frage: {e}")

async def send_application_summary(user: discord.User, user_id: int):
    """Sendet eine Zusammenfassung der Bewerbung"""
    try:
        if user_id not in pending_applications:
            return
        
        app_data = pending_applications[user_id]
        guild_id = app_data["guild_id"]
        
        summary_embed = discord.Embed(
            title="✅ Bewerbung eingereicht",
            description=f"Danke für deine Bewerbung, {user.mention}!\n\nDeine Bewerbung wurde an das Team gesendet und wird in Kürze überprüft.",
            color=discord.Color.from_rgb(0, 128, 0)
        )
        
        await user.send(embed=summary_embed)
        
        # Sende Bewerbung an Log-Kanal
        if app_data["log_channel"]:
            log_embed = discord.Embed(
                title="📋 Neue Moderator Bewerbung",
                description=f"**Bewerber:** {user.mention}",
                color=discord.Color.from_rgb(0, 0, 0)
            )
            
            # Fragen und Antworten (Kriterien ausgeblendet wie gewünscht)
            for question, answer in app_data["answers"].items():
                log_embed.add_field(
                    name=f"❓ {question}",
                    value=answer if answer else "Keine Antwort",
                    inline=False
                )
            
            log_embed.timestamp = datetime.now()
            
            # Accept/Reject Buttons
            class AcceptRejectView(discord.ui.View):
                def __init__(self, user_id, app_user, guild_id):
                    super().__init__(timeout=None)
                    self.user_id = user_id
                    self.app_user = app_user
                    self.guild_id = guild_id
                
                @discord.ui.button(label="✅ Akzeptieren", style=discord.ButtonStyle.green)
                async def accept(self, interaction: discord.Interaction, button: discord.ui.Button):
                    try:
                        # Berechtigung prüfen (Admin oder Moderator)
                        if not interaction.user.guild_permissions.manage_guild:
                            await interaction.response.send_message("❌ Du hast keine Berechtigung!", ephemeral=True)
                            return

                        cfg = mod_app_config.get(self.guild_id)
                        if cfg and cfg.get("reward_role"):
                            try:
                                await self.app_user.add_roles(cfg["reward_role"])
                            except:
                                pass
                        
                        await interaction.response.send_message(
                            f"✅ {self.app_user.mention} wurde akzeptiert!",
                            ephemeral=True
                        )
                        
                        accept_embed = discord.Embed(
                            title="🎉 Du wurdest akzeptiert!",
                            description="Glückwunsch! Du wurdest als Moderator akzeptiert!",
                            color=discord.Color.from_rgb(0, 128, 0)
                        )
                        try:
                            await self.app_user.send(embed=accept_embed)
                        except:
                            pass
                        
                        # Button deaktivieren
                        self.clear_items()
                        await interaction.message.edit(view=self)
                    except Exception as e:
                        print(f"Fehler beim Akzeptieren: {e}")
                
                @discord.ui.button(label="❌ Ablehnen", style=discord.ButtonStyle.red)
                async def reject(self, interaction: discord.Interaction, button: discord.ui.Button):
                    if not interaction.user.guild_permissions.manage_guild:
                        await interaction.response.send_message("❌ Du hast keine Berechtigung!", ephemeral=True)
                        return
                        
                    class RejectModal(discord.ui.Modal):
                        def __init__(self, app_user, parent_view):
                            super().__init__(title="Ablehnung Grund")
                            self.app_user = app_user
                            self.parent_view = parent_view
                            self.reason_input = discord.ui.TextInput(
                                label="Grund für Ablehnung",
                                placeholder="Erkläre warum...",
                                required=True,
                                style=discord.TextStyle.paragraph,
                                max_length=500
                            )
                            self.add_item(self.reason_input)
                        
                        async def on_submit(self, modal_interaction: discord.Interaction):
                            try:
                                grund = self.reason_input.value
                                
                                await modal_interaction.response.send_message(
                                    f"❌ {self.app_user.mention} wurde abgelehnt!",
                                    ephemeral=True
                                )
                                
                                reject_embed = discord.Embed(
                                    title="❌ Bewerbung abgelehnt",
                                    description=f"**Grund:** {grund}",
                                    color=discord.Color.from_rgb(255, 0, 0)
                                )
                                try:
                                    await self.app_user.send(embed=reject_embed)
                                except:
                                    pass
                                
                                # Buttons entfernen nach Ablehnung
                                self.parent_view.clear_items()
                                await modal_interaction.message.edit(view=self.parent_view)
                            except Exception as e:
                                print(f"Fehler im RejectModal: {e}")
                    
                    await interaction.response.send_modal(RejectModal(self.app_user, self))
            
            view = AcceptRejectView(user_id, user, guild_id)
            await app_data["log_channel"].send(embed=log_embed, view=view)
        
        # Aus pending_applications entfernen nachdem alles gesendet wurde
        if user_id in pending_applications:
            del pending_applications[user_id]
    except Exception as e:
        print(f"Fehler beim Senden der Zusammenfassung: {e}")

@bot.event
async def on_ready():
    print(f"✅ Bot ist online als {bot.user}")
    await bot.change_presence(
        activity=discord.Activity(type=discord.ActivityType.watching, name="Tickets 🎫"),
        status=discord.Status.online
    )
    try:
        synced = await bot.tree.sync()
        print(f"✅ {len(synced)} Commands synchronisiert")
    except Exception as e:
        print(f"❌ Fehler beim Synchronisieren: {e}")

@bot.event
async def on_member_join(member: discord.Member):
    guild = member.guild
    
    if guild.id in welcome_config:
        channel_id = welcome_config[guild.id]
        try:
            channel = bot.get_channel(channel_id)
            if channel:
                welcome_embed = discord.Embed(
                    title="🎉 Willkommen auf unserem Server!",
                    description=f"Herzlich Willkommen {member.mention}!\n\n**Hier sind ein paar wichtige Infos:**\n\n📢 Bleib über neue Ankündigungen informiert\n📊 Überprüfe den Serverstatus von unserem RP Server\n🎮 Joinen und mitspielen - Du bist willkommen!\n\nWir freuen uns, dich hier zu haben! 🚀",
                    color=discord.Color.from_rgb(0, 0, 0)
                )
                welcome_embed.timestamp = datetime.now()
                
                await channel.send(embed=welcome_embed)
        except Exception as e:
            print(f"Fehler beim Welcome-Message: {e}")

@bot.event
async def on_message(message: discord.Message):
    """Verarbeitet Antworten für Moderator Bewerbung"""
    if message.author.bot:
        return
    
    user_id = message.author.id
    
    if user_id not in pending_applications:
        await bot.process_commands(message)
        return
    
    # Das ist eine Antwort auf eine Bewerbungsfrage
    user_id = message.author.id
    if user_id in pending_applications:
        app_data = pending_applications[user_id]
        current_idx = app_data["current_question_index"]
        questions = app_data["questions"]
        
        if current_idx < len(questions):
            current_question = questions[current_idx]
            app_data["answers"][current_question] = message.content
            app_data["current_question_index"] += 1
            await message.add_reaction("✅")
            await send_next_question(message.author, user_id)
        return
    
    await bot.process_commands(message)

# AI Ticket handler
@bot.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return
    
    # AI Ticket processing
    if hasattr(bot, 'ai_tickets') and message.channel.id in bot.ai_tickets:
        ticket_data = bot.ai_tickets[message.channel.id]
        
        if "switch" in message.content.lower() or "team" in message.content.lower() or "mensch" in message.content.lower():
             if ticket_data["ping_role"]:
                await message.channel.send(f"🚨 {ticket_data['ping_role'].mention} - Ein Teammitglied wurde angefordert!")
             await message.channel.send("✅ Ich habe das Team benachrichtigt. Ein Mensch wird gleich übernehmen.")
             del bot.ai_tickets[message.channel.id]
             return

        async with message.channel.typing():
            try:
                response = client.chat.completions.create(
                    model="gpt-4o",
                    messages=[
                        {"role": "system", "content": "Du bist ein Support-Assistent für den Hamburg RP Discord Server. Verhalte dich freundlich und hilfsbereit. Wenn jemand einen Regelverstoß wie FRP (FailRP) meldet, fordere ihn höflich auf, das Format auszufüllen: Username und was genau passiert ist. Wenn die Informationen vollständig sind (Username und Hergang genannt), sag ihm dass du das Team benachrichtigst. Wenn er explizit nach einem Teammitglied fragt, sag ihm dass du das Team rufst."},
                        {"role": "user", "content": message.content}
                    ]
                )
                ai_reply = response.choices[0].message.content
                await message.channel.send(f"🤖 **KI:** {ai_reply}")
                
                if "frp" in message.content.lower() or "failrp" in message.content.lower():
                    # Basic check if format might be filled (contains 'username' or similar)
                    if any(word in message.content.lower() for word in ["username", "name", "spieler"]):
                        if ticket_data["ping_role"]:
                            await message.channel.send(f"🚨 {ticket_data['ping_role'].mention} - FRP Meldung mit Details empfangen!")
                
            except Exception as e:
                print(f"AI Error: {e}")
        return

    # Moderator Applications
    user_id = message.author.id
    if user_id in pending_applications:
        app_data = pending_applications[user_id]
        current_idx = app_data["current_question_index"]
        questions = app_data["questions"]
        
        if current_idx < len(questions):
            current_question = questions[current_idx]
            app_data["answers"][current_question] = message.content
            app_data["current_question_index"] += 1
            await message.add_reaction("✅")
            await send_next_question(message.author, user_id)
        return

    await bot.process_commands(message)

# AI Ticket handler
@bot.event
async def on_message(message: discord.Message):
    if message.author.bot:
        return
    
    # AI Ticket processing
    if hasattr(bot, 'ai_tickets') and message.channel.id in bot.ai_tickets:
        ticket_data = bot.ai_tickets[message.channel.id]
        
        # Check if user wants to switch to team via text
        content_lower = message.content.lower()
        if any(word in content_lower for word in ["team", "mensch", "support", "hilfe", "admin"]):
             if ticket_data["ping_role"]:
                await message.channel.send(f"🚨 {ticket_data['ping_role'].mention} - Ein Teammitglied wurde angefordert!")
             await message.channel.send("✅ Ich habe das Team benachrichtigt. Ein Mensch wird gleich übernehmen.")
             del bot.ai_tickets[message.channel.id]
             return

        async with message.channel.typing():
            try:
                # the newest OpenAI model is "gpt-5" which was released August 7, 2025.
                # do not change this unless explicitly requested by the user
                response = client.chat.completions.create(
                    model="gpt-4o",
                    messages=[
                        {"role": "system", "content": f"Du bist ein Support-Assistent für den Hamburg RP Discord Server. Verhalte dich freundlich und hilfsbereit. Kategorie dieses Tickets: {ticket_data.get('category', 'Allgemein')}. \n\nRegeln für Handoff:\n1. Wenn jemand ein Format ausgefüllt hat (z.B. für Partnerschaft oder Report) und alle Infos da sind, sag: 'Vielen Dank für die Informationen! Ich habe ein Teammitglied benachrichtigt, das sich das in Kürze ansehen wird.' - Beende deine Nachricht IMMER mit dem Wort [HANDOFF].\n2. Wenn der User explizit nach einem Teammitglied oder Admin fragt, sag: 'Kein Problem, ich rufe ein Teammitglied für dich.' - Beende deine Nachricht IMMER mit dem Wort [HANDOFF]."},
                        {"role": "user", "content": message.content}
                    ]
                )
                ai_reply = response.choices[0].message.content
                
                if "[HANDOFF]" in ai_reply:
                    ai_reply = ai_reply.replace("[HANDOFF]", "").strip()
                    await message.channel.send(f"🤖 **KI:** {ai_reply}")
                    if ticket_data["ping_role"]:
                        await message.channel.send(f"🚨 {ticket_data['ping_role'].mention} - KI hat das Ticket an das Team übergeben!")
                    del bot.ai_tickets[message.channel.id]
                else:
                    await message.channel.send(f"🤖 **KI:** {ai_reply}")
                
            except Exception as e:
                print(f"AI Error: {e}")
        return

    # Moderator Applications
    user_id = message.author.id
    if user_id in pending_applications:
        app_data = pending_applications[user_id]
        current_idx = app_data["current_question_index"]
        questions = app_data["questions"]
        
        if current_idx < len(questions):
            current_question = questions[current_idx]
            app_data["answers"][current_question] = message.content
            app_data["current_question_index"] += 1
            await message.add_reaction("✅")
            await send_next_question(message.author, user_id)
        return

    await bot.process_commands(message)

# Self Roles Command
@bot.tree.command(name="self-roles-setup", description="Richte Self-Roles ein")
@app_commands.describe(
    channel="Kanal für das Self-Roles Embed",
    rolle1="Erste Rolle",
    rolle2="Zweite Rolle (optional)",
    rolle3="Dritte Rolle (optional)",
    rolle4="Vierte Rolle (optional)",
    rolle5="Fünfte Rolle (optional)"
)
async def self_roles_setup(
    interaction: discord.Interaction, 
    channel: discord.TextChannel,
    rolle1: discord.Role,
    rolle2: discord.Role = None,
    rolle3: discord.Role = None,
    rolle4: discord.Role = None,
    rolle5: discord.Role = None
):
    try:
        roles = [r for r in [rolle1, rolle2, rolle3, rolle4, rolle5] if r]
        
        embed = discord.Embed(
            title="Self roles!",
            description="Hier kannst du deine eigenen Self-Roles auswählen für was du gepingt werden sollst!",
            color=discord.Color.from_rgb(0, 0, 0)
        )
        
        roles_text = "\n".join([f"• {r.mention}" for r in roles])
        embed.add_field(name="Verfügbare Rollen:", value=roles_text, inline=False)
        
        class SelfRoleView(discord.ui.View):
            def __init__(self, roles):
                super().__init__(timeout=None)
                for role in roles:
                    self.add_item(SelfRoleButton(role))
        
        class SelfRoleButton(discord.ui.Button):
            def __init__(self, role):
                super().__init__(label=role.name, style=discord.ButtonStyle.secondary, custom_id=f"role_{role.id}")
                self.role_id = role.id
            
            async def callback(self, interaction: discord.Interaction):
                role = interaction.guild.get_role(self.role_id)
                if not role:
                    await interaction.response.send_message("❌ Rolle nicht gefunden!", ephemeral=True)
                    return
                
                if role in interaction.user.roles:
                    await interaction.user.remove_roles(role)
                    await interaction.response.send_message(f"✅ Rolle {role.mention} entfernt!", ephemeral=True)
                else:
                    await interaction.user.add_roles(role)
                    await interaction.response.send_message(f"✅ Rolle {role.mention} hinzugefügt!", ephemeral=True)

        await channel.send(embed=embed, view=SelfRoleView(roles))
        await interaction.response.send_message(f"✅ Self-Roles Setup in {channel.mention} abgeschlossen!", ephemeral=True)
    except Exception as e:
        await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

@bot.tree.command(name="welcome", description="Richte einen Welcome-Kanal ein")
@app_commands.describe(channel="Der Kanal für Welcome-Nachrichten")
async def welcome(interaction: discord.Interaction, channel: discord.TextChannel):
    try:
        welcome_config[interaction.guild.id] = channel.id
        await interaction.response.send_message(
            f"✅ Welcome-Kanal erfolgreich eingerichtet!\n📝 Channel: {channel.mention}",
            ephemeral=True
        )
    except Exception as e:
        await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

@bot.tree.command(name="embed", description="Erstelle ein Custom Embed mit Text")
@app_commands.describe(
    channel="Der Kanal für das Embed",
    farbe="Hex-Farbe (z.B. FF0000 für rot)",
    titel="Der Titel",
    text="Der Text/Beschreibung"
)
async def embed(interaction: discord.Interaction, channel: discord.TextChannel, titel: str, text: str, farbe: str = "000000"):
    try:
        try:
            color = int(farbe.replace("#", ""), 16)
        except ValueError:
            color = 0
        
        embed = discord.Embed(
            title=titel,
            description=text,
            color=color
        )
        embed.timestamp = datetime.now()
        
        await channel.send(embed=embed)
        
        await interaction.response.send_message(
            "✅ Embed erfolgreich gesendet!",
            ephemeral=True
        )
    except Exception as e:
        await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

@bot.tree.command(name="rp-start", description="Starte RP Server")
@app_commands.describe(
    channel="Der Kanal für die RP Start Nachricht",
    role="Die Rolle die gelingt werden soll"
)
async def rp_start(interaction: discord.Interaction, channel: discord.TextChannel, role: discord.Role):
    try:
        rp_start_embed = discord.Embed(
            title="✅ RP Start ✅",
            description=f"Der Server ist jetzt wieder geöffnet! 👍\n\nDas RP geht also im vollen gange weiter! 👍\n\nViel Spaß wünscht euch euer\n{role.mention}",
            color=discord.Color.from_rgb(0, 128, 0)
        )
        rp_start_embed.timestamp = datetime.now()
        
        await channel.send(content="@everyone", embed=rp_start_embed)
        
        await interaction.response.send_message(
            f"✅ RP Start Nachricht gesendet!",
            ephemeral=True
        )
    except Exception as e:
        await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

@bot.tree.command(name="rp-stop", description="Stoppe RP Server")
@app_commands.describe(
    channel="Der Kanal für die RP Stop Nachricht",
    role="Die Rolle die gelingt werden soll"
)
async def rp_stop(interaction: discord.Interaction, channel: discord.TextChannel, role: discord.Role):
    try:
        rp_stop_embed = discord.Embed(
            title="🔴 RP STOP 🔴",
            description=f"Unser Server ist jetzt GESCHLOSSEN 🔒\n\n🛡️ Das RP geht morgen im vollen gange weiter.\n\nGute Nacht, wünscht euch das\n{role.mention}",
            color=discord.Color.from_rgb(255, 0, 0)
        )
        rp_stop_embed.timestamp = datetime.now()
        
        await channel.send(content="@everyone", embed=rp_stop_embed)
        
        await interaction.response.send_message(
            f"✅ RP Stop Nachricht gesendet!",
            ephemeral=True
        )
    except Exception as e:
        await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

@bot.tree.command(name="mod-apply-setup", description="Richte Moderator Bewerbung ein")
@app_commands.describe(
    channel="Kanal wo das Bewerbungs-Embed gesendet wird",
    log_channel="Kanal wo Bewerbungen geloggt und akzeptiert/abgelehnt werden",
    frage1="Frage 1",
    frage2="Frage 2",
    frage3="Frage 3",
    frage4="Frage 4",
    frage5="Frage 5",
    frage6="Frage 6",
    frage7="Frage 7",
    frage8="Frage 8",
    frage9="Frage 9",
    frage10="Frage 10",
    kriterium1="Kriterium 1",
    kriterium2="Kriterium 2",
    kriterium3="Kriterium 3",
    kriterium4="Kriterium 4",
    kriterium5="Kriterium 5",
    allowed_role="Rolle die bewerben darf (optional)",
    deny_role="Rolle die NICHT bewerben darf (optional)",
    reward_role="Rolle die man bekommt wenn angenommen (optional)"
)
async def mod_apply_setup(
    interaction: discord.Interaction, 
    channel: discord.TextChannel,
    log_channel: discord.TextChannel,
    frage1: str, frage2: str, frage3: str, frage4: str, frage5: str,
    frage6: str, frage7: str, frage8: str, frage9: str, frage10: str,
    kriterium1: str, kriterium2: str, kriterium3: str, kriterium4: str, kriterium5: str,
    allowed_role: discord.Role = None,
    deny_role: discord.Role = None,
    reward_role: discord.Role = None
):
    try:
        questions = [frage1, frage2, frage3, frage4, frage5, frage6, frage7, frage8, frage9, frage10]
        criteria = [kriterium1, kriterium2, kriterium3, kriterium4, kriterium5]
        
        mod_app_config[interaction.guild.id] = {
            "channel": channel,
            "log_channel": log_channel,
            "questions": questions,
            "criteria": criteria,
            "allowed_role": allowed_role,
            "deny_role": deny_role,
            "reward_role": reward_role,
            "closed": False
        }
        
        criteria_text = "\n".join([f"• {c}" for c in criteria])
        
        embed = discord.Embed(
            title="🛡️ Moderator Bewerbung",
            description="Willst du Moderator werden?\n\n⚠️ **WICHTIG:** Diese Bewerbung ist nur für ernsthafte Kandidaten! Spaßbewerbungen führen zu Sperren!\n\n📋 **Kriterien:**\n" + criteria_text + "\n\nWähle die Option unten um zu beginnen.",
            color=discord.Color.from_rgb(0, 0, 0)
        )
        
        view = ModApplyDropdownView(interaction.guild.id)
        await channel.send(embed=embed, view=view)
        
        await interaction.response.send_message(
            f"✅ Moderator Bewerbung eingerichtet!\n📋 Kriterien und Fragen gespeichert!",
            ephemeral=True
        )
    except Exception as e:
        await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

@bot.tree.command(name="mod-apply-open", description="Öffne Moderator Bewerbungen")
async def mod_apply_open(interaction: discord.Interaction):
    try:
        if interaction.guild.id not in mod_app_config:
            await interaction.response.send_message(
                "❌ Moderator Bewerbung ist nicht konfiguriert!",
                ephemeral=True
            )
            return
        
        mod_app_config[interaction.guild.id]["closed"] = False
        
        await interaction.response.send_message(
            "✅ Moderator Bewerbungen sind jetzt OFFEN!",
            ephemeral=True
        )
    except Exception as e:
        await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

@bot.tree.command(name="mod-apply-close", description="Schließe Moderator Bewerbungen")
async def mod_apply_close(interaction: discord.Interaction):
    try:
        if interaction.guild.id not in mod_app_config:
            await interaction.response.send_message(
                "❌ Moderator Bewerbung ist nicht konfiguriert!",
                ephemeral=True
            )
            return
        
        mod_app_config[interaction.guild.id]["closed"] = True
        
        await interaction.response.send_message(
            "✅ Moderator Bewerbungen sind jetzt GESCHLOSSEN!",
            ephemeral=True
        )
    except Exception as e:
        await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

@bot.tree.command(name="ticket-embed", description="Erstelle ein Ticket Support Embed")
@app_commands.describe(
    channel="Der Kanal, in dem das Ticket-Embed gesendet wird",
    category="Die Kategorie, in der Tickets erstellt werden",
    ping_role="Die Rolle die gepingt wird (Pflichtfeld)",
    log_channel="Der Kanal für Ticket Logs (optional)",
    access_role1="Rolle 1 mit Zugriff auf Tickets (optional)",
    access_role2="Rolle 2 mit Zugriff auf Tickets (optional)",
    access_role3="Rolle 3 mit Zugriff auf Tickets (optional)",
    access_role4="Rolle 4 mit Zugriff auf Tickets (optional)",
    access_role5="Rolle 5 mit Zugriff auf Tickets (optional)",
    close_role1="Rolle 1 die Tickets schließen kann (optional)",
    close_role2="Rolle 2 die Tickets schließen kann (optional)",
    close_role3="Rolle 3 die Tickets schließen kann (optional)"
)
async def ticket_embed(
    interaction: discord.Interaction,
    channel: discord.TextChannel,
    category: discord.CategoryChannel,
    ping_role: discord.Role,
    log_channel: discord.TextChannel = None,
    access_role1: discord.Role = None,
    access_role2: discord.Role = None,
    access_role3: discord.Role = None,
    access_role4: discord.Role = None,
    access_role5: discord.Role = None,
    close_role1: discord.Role = None,
    close_role2: discord.Role = None,
    close_role3: discord.Role = None
):
    try:
        allowed_roles = [r for r in [access_role1, access_role2, access_role3, access_role4, access_role5] if r is not None]
        close_roles = [r for r in [close_role1, close_role2, close_role3] if r is not None]
        
        embed = discord.Embed(
            title="Hamburg Ticket Support",
            description="Wähle eine Kategorie aus dem Dropdown-Menü unten, um ein privates Support-Ticket zu erstellen. Unser Support-Team wird dir schnell und professionell helfen.",
            color=discord.Color.from_rgb(0, 0, 0)
        )
        
        # Add Logo to the Setup Embed
        logo_file = discord.File("attached_assets/Ein_futuristisches_L_1766764075326.png", filename="logo.png")
        embed.set_thumbnail(url="attachment://logo.png")
        
        view = TicketDropdownView(category, allowed_roles, close_roles, log_channel, ping_role)
        await channel.send(file=logo_file, embed=embed, view=view)
        
        await interaction.response.send_message(
            f"✅ Ticket-Embed erstellt!",
            ephemeral=True
        )
    except Exception as e:
        await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

giveaways = {}

# ========== SHIFT SYSTEM CLASSES ==========

class ShiftView(discord.ui.View):
    def __init__(self, guild_id: int):
        super().__init__(timeout=None)
        self.guild_id = guild_id
    
    @discord.ui.button(label="▶️ Shift starten", style=discord.ButtonStyle.green)
    async def start_shift(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            user_id = interaction.user.id
            
            if user_id in active_shifts:
                await interaction.response.send_message(
                    "⚠️ Du hast bereits einen aktiven Shift!",
                    ephemeral=True
                )
                return
            
            if user_id in vacation_requests:
                vac = vacation_requests[user_id]
                if vac["guild_id"] == self.guild_id:
                    await interaction.response.send_message(
                        f"❌ Du bist im Urlaub bis {vac['end_date']}!",
                        ephemeral=True
                    )
                    return
            
            active_shifts[user_id] = {
                "start_time": datetime.now(),
                "guild_id": self.guild_id
            }
            
            config = shift_config.get(self.guild_id)
            if config and config.get("online_role"):
                try:
                    role = interaction.guild.get_role(config["online_role"])
                    if role:
                        await interaction.user.add_roles(role)
                except:
                    pass
            
            log_channel = interaction.guild.get_channel(config.get("log_channel")) if config else None
            if log_channel:
                log_embed = discord.Embed(
                    title="✅ Shift gestartet",
                    description=f"**Admin:** {interaction.user.mention}\n**Zeit:** <t:{int(datetime.now().timestamp())}:f>",
                    color=discord.Color.from_rgb(0, 128, 0),
                    timestamp=datetime.now()
                )
                await log_channel.send(embed=log_embed)
            
            await interaction.response.send_message(
                "✅ Dein Shift wurde gestartet!",
                ephemeral=True
            )
        except Exception as e:
            print(f"Fehler: {e}")
            await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)
    
    @discord.ui.button(label="⏹️ Shift beenden", style=discord.ButtonStyle.red)
    async def end_shift(self, interaction: discord.Interaction, button: discord.ui.Button):
        try:
            user_id = interaction.user.id
            
            if user_id not in active_shifts:
                await interaction.response.send_message(
                    "⚠️ Du hast keinen aktiven Shift!",
                    ephemeral=True
                )
                return
            
            shift_data = active_shifts[user_id]
            start_time = shift_data["start_time"]
            end_time = datetime.now()
            duration = (end_time - start_time).total_seconds() / 60
            
            if user_id not in shift_history:
                shift_history[user_id] = []
            
            shift_history[user_id].append({
                "start": start_time,
                "end": end_time,
                "duration": duration
            })
            
            del active_shifts[user_id]
            
            config = shift_config.get(self.guild_id)
            if config and config.get("offline_role"):
                try:
                    role = interaction.guild.get_role(config["offline_role"])
                    if role:
                        await interaction.user.add_roles(role)
                except:
                    pass
            
            if config and config.get("online_role"):
                try:
                    role = interaction.guild.get_role(config["online_role"])
                    if role:
                        await interaction.user.remove_roles(role)
                except:
                    pass
            
            log_channel = interaction.guild.get_channel(config.get("log_channel")) if config else None
            if log_channel:
                log_embed = discord.Embed(
                    title="⏹️ Shift beendet",
                    description=f"**Admin:** {interaction.user.mention}\n**Dauer:** {int(duration)} Minuten\n**Ende:** <t:{int(end_time.timestamp())}:f>",
                    color=discord.Color.from_rgb(255, 0, 0)
                )
                log_embed.timestamp = datetime.now()
                await log_channel.send(embed=log_embed)
            
            await interaction.response.send_message(
                f"✅ Shift beendet! Dauer: {int(duration)} Minuten",
                ephemeral=True
            )
        except Exception as e:
            print(f"Fehler: {e}")
            await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

class VacationModal(discord.ui.Modal):
    def __init__(self, guild_id: int):
        super().__init__(title="Urlaubsantrag")
        self.guild_id = guild_id
        self.add_item(discord.ui.TextInput(
            label="Grund",
            placeholder="Z.B. Krank, Urlaub, Persönlich",
            required=True,
            max_length=100
        ))
        self.add_item(discord.ui.TextInput(
            label="Rückkehr Datum (YYYY-MM-DD)",
            placeholder="2025-01-05",
            required=True,
            max_length=10
        ))
    
    async def on_submit(self, interaction: discord.Interaction):
        try:
            reason = self.children[0].value
            return_date = self.children[1].value
            
            user_id = interaction.user.id
            vacation_requests[user_id] = {
                "reason": reason,
                "end_date": return_date,
                "guild_id": self.guild_id,
                "started": datetime.now()
            }
            
            config = shift_config.get(self.guild_id)
            if config and config.get("vacation_role"):
                try:
                    role = interaction.guild.get_role(config["vacation_role"])
                    if role:
                        await interaction.user.add_roles(role)
                except:
                    pass
            
            if config and config.get("online_role"):
                try:
                    role = interaction.guild.get_role(config["online_role"])
                    if role:
                        await interaction.user.remove_roles(role)
                except:
                    pass
            
            log_channel = interaction.guild.get_channel(config.get("log_channel")) if config else None
            if log_channel:
                log_embed = discord.Embed(
                    title="🏖️ Urlaubsantrag",
                    description=f"**Admin:** {interaction.user.mention}\n**Grund:** {reason}\n**Rückkehr:** {return_date}",
                    color=discord.Color.from_rgb(255, 165, 0)
                )
                log_embed.timestamp = datetime.now()
                await log_channel.send(embed=log_embed)
            
            await interaction.response.send_message(
                f"✅ Urlaubsantrag akzeptiert bis {return_date}",
                ephemeral=True
            )
        except Exception as e:
            print(f"Fehler: {e}")
            await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

@bot.tree.command(name="giveaway", description="Starte ein Giveaway")
@app_commands.describe(
    channel="Der Kanal für das Giveaway",
    titel="Titel des Giveaways",
    beschreibung="Beschreibung des Giveaways",
    gewinner="Anzahl der Gewinner",
    dauer="Dauer in Minuten",
    allowed_role="Rolle die beitreten darf (optional)",
    denied_role="Rolle die nicht beitreten darf (optional)"
)
async def giveaway(
    interaction: discord.Interaction,
    channel: discord.TextChannel,
    titel: str,
    beschreibung: str,
    gewinner: int,
    dauer: int,
    allowed_role: discord.Role = None,
    denied_role: discord.Role = None
):
    try:
        import random
        
        giveaway_id = interaction.id
        giveaway_data = {
            "channel": channel,
            "titel": titel,
            "beschreibung": beschreibung,
            "gewinner_count": gewinner,
            "participants": set(),
            "allowed_role": allowed_role,
            "denied_role": denied_role,
            "creator": interaction.user,
            "started_at": datetime.now()
        }
        giveaways[giveaway_id] = giveaway_data
        
        embed = discord.Embed(
            title=f"🎉 {titel}",
            description=beschreibung,
            color=discord.Color.from_rgb(0, 0, 0)
        )
        embed.add_field(
            name="👥 Gewinner",
            value=f"**{gewinner}** Gewinner",
            inline=True
        )
        embed.add_field(
            name="⏱️ Zeit",
            value=f"{dauer} Minuten",
            inline=True
        )
        
        class GiveawayView(discord.ui.View):
            def __init__(self, giveaway_id):
                super().__init__(timeout=None)
                self.giveaway_id = giveaway_id
            
            @discord.ui.button(label="✨ Beitreten", style=discord.ButtonStyle.green, emoji="🎊")
            async def enter(self, interaction: discord.Interaction, button: discord.ui.Button):
                if self.giveaway_id not in giveaways:
                    await interaction.response.send_message("❌ Giveaway nicht gefunden!", ephemeral=True)
                    return
                
                ga = giveaways[self.giveaway_id]
                user = interaction.user
                
                if ga["denied_role"] and ga["denied_role"] in user.roles:
                    await interaction.response.send_message(
                        "❌ Du darfst nicht an diesem Giveaway beitreten!",
                        ephemeral=True
                    )
                    return
                
                if ga["allowed_role"] and ga["allowed_role"] not in user.roles:
                    await interaction.response.send_message(
                        f"❌ Du brauchst die Rolle {ga['allowed_role'].mention}!",
                        ephemeral=True
                    )
                    return
                
                if user.id in ga["participants"]:
                    await interaction.response.send_message(
                        "✅ Du bist bereits beigetreten!",
                        ephemeral=True
                    )
                else:
                    ga["participants"].add(user.id)
                    await interaction.response.send_message(
                        f"✅ Du bist beigetreten! ({len(ga['participants'])} Teilnehmer)",
                        ephemeral=True
                    )
        
        view = GiveawayView(giveaway_id)
        msg = await channel.send(embed=embed, view=view)
        giveaway_data["message"] = msg
        
        await interaction.response.send_message(
            f"✅ Giveaway gestartet! {channel.mention}\n⏱️ Endet in {dauer} Minuten",
            ephemeral=True
        )
        
        # Giveaway Timer
        await asyncio.sleep(dauer * 60)
        
        if giveaway_id in giveaways:
            ga = giveaways[giveaway_id]
            participants = list(ga["participants"])
            
            if len(participants) == 0:
                winner_text = "❌ Keine Teilnehmer!"
                winners = []
            else:
                winners = random.sample(participants, min(ga["gewinner_count"], len(participants)))
                winner_mentions = []
                for winner_id in winners:
                    try:
                        user = await bot.fetch_user(winner_id)
                        winner_mentions.append(user.mention)
                    except:
                        pass
                winner_text = "\n".join(winner_mentions) if winner_mentions else "❌ Keine Gewinner gefunden!"
            
            result_embed = discord.Embed(
                title=f"🎉 {ga['titel']} - GEWINNER!",
                description=f"**Gewinner:**\n{winner_text}",
                color=discord.Color.from_rgb(0, 128, 0)
            )
            result_embed.add_field(
                name="👥 Teilnehmer",
                value=f"{len(participants)}",
                inline=True
            )
            
            await ga["channel"].send(embed=result_embed)
            del giveaways[giveaway_id]
    
    except Exception as e:
        print(f"Fehler beim Giveaway: {e}")
        await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

@bot.tree.command(name="shift-setup", description="Richte das Shift System ein")
@app_commands.describe(
    log_channel="Kanal für Shift Logs",
    online_role="Rolle wenn Admin online ist",
    offline_role="Rolle wenn Admin offline ist",
    vacation_role="Rolle wenn Admin im Urlaub ist"
)
async def shift_setup(interaction: discord.Interaction, log_channel: discord.TextChannel, online_role: discord.Role, offline_role: discord.Role, vacation_role: discord.Role):
    try:
        shift_config[interaction.guild.id] = {
            "log_channel": log_channel.id,
            "online_role": online_role.id,
            "offline_role": offline_role.id,
            "vacation_role": vacation_role.id
        }
        embed = discord.Embed(title="⏱️ Shift System", description="Verwalte deine Shifts\n▶️ - Shift starten\n⏹️ - Shift beenden\n🏖️ - Urlaub verwalten", color=discord.Color.from_rgb(0, 0, 0))
        
        class VacationView(discord.ui.View):
            def __init__(self, guild_id):
                super().__init__(timeout=None)
                self.guild_id = guild_id
            
            @discord.ui.button(label="🏖️ Urlaub beantragen", style=discord.ButtonStyle.primary)
            async def vacation_req(self, interaction: discord.Interaction, button: discord.ui.Button):
                await interaction.response.send_modal(VacationModal(self.guild_id))
            
            @discord.ui.button(label="🔙 Urlaub beenden", style=discord.ButtonStyle.secondary)
            async def vacation_end_btn(self, interaction: discord.Interaction, button: discord.ui.Button):
                if interaction.user.id not in vacation_requests:
                    await interaction.response.send_message("❌ Du bist nicht im Urlaub!", ephemeral=True)
                    return
                
                # Logic copied from vacation_end command
                vac = vacation_requests[interaction.user.id]
                config = shift_config.get(interaction.guild.id)
                if config and config.get("vacation_role"):
                    role = interaction.guild.get_role(config["vacation_role"])
                    if role:
                        try: await interaction.user.remove_roles(role)
                        except: pass
                if config and config.get("offline_role"):
                    role = interaction.guild.get_role(config["offline_role"])
                    if role:
                        try: await interaction.user.add_roles(role)
                        except: pass
                del vacation_requests[interaction.user.id]
                await interaction.response.send_message("✅ Urlaub beendet!", ephemeral=True)

        view = ShiftView(interaction.guild.id)
        # Add Vacation buttons to the Shift System message
        vac_view = VacationView(interaction.guild.id)
        for item in vac_view.children:
            view.add_item(item)

        embed.add_field(name="Status", value="Klick auf einen Button um zu starten", inline=False)
        await interaction.channel.send(embed=embed, view=view)
        await interaction.response.send_message(f"✅ Shift System eingerichtet in {log_channel.mention}!", ephemeral=True)
    except Exception as e:
        await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

@bot.tree.command(name="shift-leaderboard", description="Zeige Shift Leaderboard")
async def shift_leaderboard(interaction: discord.Interaction):
    try:
        if not shift_history:
            await interaction.response.send_message("❌ Keine Daten vorhanden!", ephemeral=True)
            return
        lb_data = []
        for user_id, shifts in shift_history.items():
            total = sum(s["duration"] for s in shifts)
            lb_data.append((user_id, total, len(shifts)))
        lb_data.sort(key=lambda x: x[1], reverse=True)
        embed = discord.Embed(title="🏆 Shift Leaderboard", color=discord.Color.from_rgb(255, 215, 0))
        for i, (uid, total, count) in enumerate(lb_data[:10]):
            try:
                user = await bot.fetch_user(uid)
                embed.add_field(name=f"#{i+1} {user.name}", value=f"⏱️ {int(total)} Min ({count} Shifts)", inline=False)
            except:
                pass
        await interaction.response.send_message(embed=embed)
    except Exception as e:
        await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

@bot.tree.command(name="admin-status", description="Zeige Admin Status gruppiert nach Rollen")
@app_commands.describe(
    role1="Erste Admin Rolle",
    role2="Zweite Admin Rolle (optional)",
    role3="Dritte Admin Rolle (optional)",
    role4="Vierte Admin Rolle (optional)",
    role5="Fünfte Admin Rolle (optional)"
)
async def admin_status(interaction: discord.Interaction, role1: discord.Role, role2: discord.Role = None, role3: discord.Role = None, role4: discord.Role = None, role5: discord.Role = None):
    try:
        selected_roles = [r for r in [role1, role2, role3, role4, role5] if r]
        embed = discord.Embed(title="👥 Admin Status", color=discord.Color.from_rgb(0, 0, 0), timestamp=datetime.now())
        
        seen_members = set()
        
        for role in selected_roles:
            members_text = []
            # Sort members: online/shift first
            sorted_members = sorted(role.members, key=lambda m: (m.status != discord.Status.online, m.name))
            
            for member in sorted_members:
                if member.bot or member.id in seen_members:
                    continue
                
                status_emoji = "🔴"
                status_text = "Offline"
                
                if member.id in active_shifts:
                    status_emoji = "🟢"
                    status_text = "Im Shift"
                elif member.id in vacation_requests:
                    vac = vacation_requests[member.id]
                    status_emoji = "🏖️"
                    status_text = f"Abgemeldet (bis {vac['end_date']})"
                elif member.status == discord.Status.online:
                    status_emoji = "🟢"
                    status_text = "Online"
                elif member.status == discord.Status.idle:
                    status_emoji = "🟡"
                    status_text = "Abwesend"
                elif member.status == discord.Status.dnd:
                    status_emoji = "🔴"
                    status_text = "Bitte nicht stören"

                members_text.append(f"{status_emoji} **{member.name}** - {status_text}")
                seen_members.add(member.id)
            
            if members_text:
                embed.add_field(name=f"📌 {role.name}", value="\n".join(members_text), inline=False)
        
        if not embed.fields:
            embed.description = "Keine Mitglieder in den ausgewählten Rollen gefunden."

        await interaction.response.send_message(embed=embed)
        
        # Auto-update task (optional, but keep it simple for now)
    except Exception as e:
        await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

@bot.tree.command(name="vacation-end", description="Beende deinen Urlaub")
async def vacation_end(interaction: discord.Interaction):
    try:
        if interaction.user.id not in vacation_requests:
            await interaction.response.send_message("❌ Du bist nicht im Urlaub!", ephemeral=True)
            return
        vac = vacation_requests[interaction.user.id]
        config = shift_config.get(interaction.guild.id)
        if config and config.get("vacation_role"):
            role = interaction.guild.get_role(config["vacation_role"])
            if role:
                await interaction.user.remove_roles(role)
        if config and config.get("offline_role"):
            role = interaction.guild.get_role(config["offline_role"])
            if role:
                await interaction.user.add_roles(role)
        del vacation_requests[interaction.user.id]
        await interaction.response.send_message("✅ Urlaub beendet!", ephemeral=True)
    except Exception as e:
        await interaction.response.send_message(f"❌ Fehler: {str(e)}", ephemeral=True)

if __name__ == "__main__":
    token = os.getenv("DISCORD_TOKEN")
    if not token:
        print("❌ Fehler: DISCORD_TOKEN nicht gefunden!")
        exit(1)

    bot.run(token)
