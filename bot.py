import os
import sys
import discord
from discord import app_commands
from discord.ext import commands
from anthropic import Anthropic
from dotenv import load_dotenv
from pathlib import Path

from database import Database
from context_manager import ContextManager
from startup_check import verify_claude_access
from discord_format import pack_embeds, split_field

# Load environment variables
load_dotenv()

# Configuration
DISCORD_TOKEN = os.getenv('DISCORD_BOT_TOKEN')
ANTHROPIC_API_KEY = os.getenv('ANTHROPIC_API_KEY')
MAX_HISTORY = int(os.getenv('MAX_HISTORY_MESSAGES', '50'))
CLAUDE_MODEL = os.getenv('CLAUDE_MODEL', 'claude-sonnet-5-5')
DB_PATH = os.getenv('DATABASE_PATH', './data/clyde.db')

# Ensure data directory exists
Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)

# Initialize components
intents = discord.Intents.default()
intents.message_content = True
intents.members = True

bot = commands.Bot(command_prefix='!', intents=intents)
anthropic_client = Anthropic(api_key=ANTHROPIC_API_KEY)
db = Database(DB_PATH)
context_manager = ContextManager(db, MAX_HISTORY)


@bot.event
async def on_ready():
    """Initialize bot when ready."""
    print(f'{bot.user} has connected to Discord!')
    await db.init_db()
    print('Database initialized')

    # One-time: link old name-based persona mappings to channel IDs, so renames can't break them.
    def find_channels(name):
        return [(str(c.id), c.name) for c in bot.get_all_channels()
                if isinstance(c, discord.TextChannel) and c.name.lower() == name.lower()]
    linked, unmatched = await db.migrate_legacy_mappings(find_channels)
    if linked or unmatched:
        print(f"Channel mappings: linked {linked} by channel ID; not found: {', '.join('#' + n for n in unmatched) or 'none'}")

    # Sync slash commands
    try:
        synced = await bot.tree.sync()
        print(f'Synced {len(synced)} command(s)')
    except Exception as e:
        print(f'Error syncing commands: {e}')


@bot.event
async def on_message(message):
    """Handle incoming messages."""
    # Ignore messages from the bot itself
    if message.author == bot.user:
        return

    print(f"Received message from {message.author.display_name}: {message.content[:50]}")

    # Store message in database
    await db.add_message(
        str(message.channel.id),
        str(message.author.id),
        message.author.display_name,
        message.content
    )

    # Only respond if bot is mentioned
    if bot.user.mentioned_in(message):
        print(f"Bot mentioned, preparing response...")
        async with message.channel.typing():
            try:
                # Determine which persona to use based on priority:
                # 1. Check if any mentioned channels have persona mappings
                # 2. Check if current channel has a persona mapping
                # 3. Check if there's a manual persona override for this channel
                # 4. Use normal mode

                active_persona = None
                override_channel_name = None

                # Check mentioned channels first (highest priority)
                if message.channel_mentions:
                    for mentioned_channel in message.channel_mentions:
                        mentioned_persona = await db.get_channel_persona(str(mentioned_channel.id))
                        if mentioned_persona:
                            active_persona = mentioned_persona
                            override_channel_name = mentioned_channel.name
                            print(f"Using persona '{active_persona}' from mentioned channel #{mentioned_channel.name}")
                            break

                # If no mentioned channel has a mapping, check current channel
                if not active_persona:
                    # A thread uses its parent channel's persona.
                    for ch in (message.channel, getattr(message.channel, 'parent', None)):
                        if ch is None:
                            continue
                        active_persona = await db.get_channel_persona(str(ch.id))
                        if active_persona:
                            print(f"Using persona '{active_persona}' from channel #{getattr(ch, 'name', '?')}")
                            break

                # If still no persona, check manual override
                if not active_persona:
                    active_persona = await db.get_active_persona(str(message.channel.id))
                    if active_persona:
                        print(f"Using manually set persona '{active_persona}'")

                # Build context with the determined persona
                channel_name = override_channel_name or (message.channel.name if hasattr(message.channel, 'name') else None)
                system_prompt = await context_manager.build_system_prompt(
                    str(message.channel.id),
                    channel_name,
                    override_persona=active_persona
                )
                messages = await context_manager.prepare_messages_for_claude(
                    str(message.channel.id),
                    message.content,
                    message.author.display_name
                )

                print(f"Calling Claude API with model: {CLAUDE_MODEL}")

                # Call Claude API
                # Sonnet 5.5 always thinks adaptively; "low" effort keeps chat replies fast
                # and skips thinking on most simple messages. Thinking counts toward
                # max_tokens, so leave headroom (reply length is set by the system prompt).
                # Server-side fallback retries on another model if a request is declined.
                response = anthropic_client.beta.messages.create(
                    model=CLAUDE_MODEL,
                    max_tokens=2000,
                    output_config={"effort": "low"},
                    betas=["server-side-fallback-2026-07-01"],
                    fallbacks="default",
                    system=system_prompt,
                    messages=messages
                )

                # The response may start with thinking/fallback blocks, so collect text blocks only
                reply = "".join(b.text for b in response.content if b.type == "text").strip()
                if response.stop_reason == "refusal" or not reply:
                    print(f"No usable reply (stop_reason={response.stop_reason})")
                    await message.reply("*strums a discordant chord* Alas, that's a tale I cannot tell.")
                    return
                print(f"Got response from Claude: {reply[:50]}")

                # Store bot's response (without indicator to keep history clean)
                await db.add_message(
                    str(message.channel.id),
                    str(bot.user.id),
                    bot.user.display_name,
                    reply
                )

                if active_persona:
                    reply_with_indicator = f"**[Speaking as {active_persona.title()}]**\n\n{reply}"
                else:
                    reply_with_indicator = reply

                # Send response with indicator (split into max 2 messages if too long)
                if len(reply_with_indicator) <= 2000:
                    await message.reply(reply_with_indicator)
                else:
                    # Split into 2 messages at roughly the midpoint, preferring paragraph or sentence boundaries
                    midpoint = len(reply_with_indicator) // 2

                    # Try to find a good split point near the middle
                    split_point = midpoint

                    # Look for paragraph break near midpoint
                    para_split = reply_with_indicator.find('\n\n', midpoint - 200, midpoint + 200)
                    if para_split != -1:
                        split_point = para_split + 2
                    else:
                        # Look for sentence break near midpoint
                        sentence_split = reply_with_indicator.find('. ', midpoint - 100, midpoint + 100)
                        if sentence_split != -1:
                            split_point = sentence_split + 2

                    first_part = reply_with_indicator[:split_point].strip()
                    second_part = reply_with_indicator[split_point:].strip()

                    # Send first part as reply, second as follow-up
                    await message.reply(first_part)
                    if second_part:
                        await message.channel.send(second_part)

            except Exception as e:
                error_msg = f"Sorry, I encountered an error: {type(e).__name__}: {str(e)}"
                await message.reply(error_msg)
                print(f"ERROR: {type(e).__name__}: {str(e)}")
                import traceback
                traceback.print_exc()

    # Process other commands
    await bot.process_commands(message)


@bot.tree.command(name="persona", description="Map a channel to a persona")
@app_commands.describe(
    name="Name of the persona (or 'off' to remove mapping)",
    channel="The channel to map (must be a real channel in this server)"
)
async def persona(interaction: discord.Interaction, name: str, channel: discord.TextChannel):
    """Map a channel to a persona."""
    if name.lower() == 'off':
        await db.remove_channel_persona(str(channel.id), channel.name)
        await interaction.response.send_message(f"Removed persona mapping from #{channel.name}")
    else:
        # Validate persona exists
        persona_data = await db.get_persona(name)
        if not persona_data:
            await interaction.response.send_message(
                f"Persona '{name}' not found. Use `/list_personas` to see available personas."
            )
            return

        # Map channel to persona
        await db.set_channel_persona(str(channel.id), channel.name, name.lower())
        await interaction.response.send_message(
            f"Channel #{channel.name} is now mapped to persona **{name.title()}**! 🎭\n"
            f"When I'm mentioned in #{channel.name}, I'll respond as {name.title()}."
        )


@bot.tree.command(name="define_persona", description="Define a new persona")
@app_commands.describe(
    name="Name of the persona",
    description="Brief description of who they are",
    personality="Personality traits and characteristics",
    speaking_style="How they talk and express themselves",
)
async def define_persona(
    interaction: discord.Interaction,
    name: str,
    description: str,
    personality: str,
    speaking_style: str = None
):
    """Define a new persona."""
    persona_data = {
        'description': description,
        'personality': personality,
        'speaking_style': speaking_style or 'Natural and conversational',
        'key_events': [],
        'catch_phrases': []
    }

    await db.add_persona(name, persona_data)
    await interaction.response.send_message(
        f"Persona '{name}' has been created! Use `/add_event` and `/add_phrase` to add more details."
    )


@bot.tree.command(name="add_event", description="Add a key event/memory to a persona")
@app_commands.describe(
    persona="Name of the persona",
    event="Description of the event or memory"
)
async def add_event(interaction: discord.Interaction, persona: str, event: str):
    """Add a key event to a persona."""
    persona_data = await db.get_persona(persona)
    if not persona_data:
        await interaction.response.send_message(f"Persona '{persona}' not found.")
        return

    persona_data['key_events'].append(event)
    await db.add_persona(persona, persona_data)
    await interaction.response.send_message(f"Added event to {persona}: {event}")


@bot.tree.command(name="add_phrase", description="Add a catch phrase to a persona")
@app_commands.describe(
    persona="Name of the persona",
    phrase="The catch phrase"
)
async def add_phrase(interaction: discord.Interaction, persona: str, phrase: str):
    """Add a catch phrase to a persona."""
    persona_data = await db.get_persona(persona)
    if not persona_data:
        await interaction.response.send_message(f"Persona '{persona}' not found.")
        return

    persona_data['catch_phrases'].append(phrase)
    await db.add_persona(persona, persona_data)
    await interaction.response.send_message(f"Added catch phrase to {persona}: {phrase}")


@bot.tree.command(name="list_personas", description="List all available personas")
async def list_personas(interaction: discord.Interaction):
    """List all available personas."""
    personas = await db.list_personas()
    if personas:
        await interaction.response.send_message(f"Available personas: {', '.join(personas)}")
    else:
        await interaction.response.send_message("No personas defined yet. Use `/define_persona` to create one!")


@bot.tree.command(name="show_persona", description="Show details of a persona")
@app_commands.describe(persona="Name of the persona")
async def show_persona(interaction: discord.Interaction, persona: str):
    """Show persona details."""
    persona_data = await db.get_persona(persona)
    if not persona_data:
        await interaction.response.send_message(f"Persona '{persona}' not found.")
        return

    # Long persona text is split to fit Discord's embed limits, across several messages if needed.
    fields = []
    fields += split_field("Description", persona_data['description'])
    fields += split_field("Personality", persona_data['personality'])
    fields += split_field("Speaking Style", persona_data['speaking_style'])
    if persona_data['key_events']:
        fields += split_field("Key Events", '\n'.join(f"• {e}" for e in persona_data['key_events']))
    if persona_data['catch_phrases']:
        fields += split_field("Catch Phrases", '\n'.join(f"• {p}" for p in persona_data['catch_phrases']))

    groups = pack_embeds(fields) or [[]]
    for i, group in enumerate(groups):
        title = f"Persona: {persona.title()}" + (f" ({i + 1}/{len(groups)})" if len(groups) > 1 else "")
        embed = discord.Embed(title=title, color=0x00ff00)
        for name, value in group:
            embed.add_field(name=name, value=value, inline=False)
        if i == 0:
            await interaction.response.send_message(embed=embed)
        else:
            await interaction.followup.send(embed=embed)


@bot.tree.command(name="channel_mappings", description="List all channel-persona mappings")
async def channel_mappings(interaction: discord.Interaction):
    """List all channel-persona mappings."""
    mappings = await db.list_channel_mappings()
    unlinked = await db.list_unlinked_legacy_mappings()

    if not mappings and not unlinked:
        await interaction.response.send_message("No channel-persona mappings set up yet. Use `/persona` to create one!")
        return

    embed = discord.Embed(title="Channel → Persona Mappings", color=0xff9900)

    # Always show the channel's current name; users never see channel IDs.
    for mapping in mappings[:25]:
        channel = bot.get_channel(int(mapping['channel_id']))
        if channel is not None:
            channel_display = f"#{channel.name}"
        else:
            channel_display = f"#{mapping['channel_name']} (channel no longer exists)"
        embed.add_field(
            name=channel_display,
            value=f"→ **{mapping['persona_name'].title()}**",
            inline=False
        )
    for mapping in unlinked[:max(0, 25 - len(mappings))]:
        embed.add_field(
            name=f"#{mapping['channel_name']}",
            value=f"→ **{mapping['persona_name'].title()}** (not linked yet — run `/persona` again for this channel)",
            inline=False
        )

    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="help", description="Show help documentation for all commands")
async def help_command(interaction: discord.Interaction):
    """Show help documentation."""
    embed = discord.Embed(
        title="Clude the Bard - Help",
        description="I'm a friendly chatbot powered by Claude AI. Here's how to use me:",
        color=0x00ff00
    )

    embed.add_field(
        name="💬 Chat with me",
        value="Just mention me in a message: @cludethebard how are you?",
        inline=False
    )

    embed.add_field(
        name="🎭 Persona System",
        value=(
            "I can roleplay as different personas! **How it works:**\n"
            "1. First, set up channel mappings: `/persona ravis #rat-gpt`\n"
            "2. Now when you @ me in #rat-gpt, I'll be Ravis!\n"
            "3. You can also mention channels: '@cludethebard #rat-gpt what do you think?' → I respond as Ravis from any channel!\n"
            "4. View mappings: `/channel_mappings` | Remove: `/persona off #channel`"
        ),
        inline=False
    )

    embed.add_field(
        name="📊 /status",
        value="Check my current status and active persona",
        inline=False
    )

    embed.add_field(
        name="🎭 /persona [name] [channel]",
        value="Map a channel to a persona (e.g., `/persona ravis #rat-gpt`). Use `/persona off #channel` to remove.",
        inline=False
    )

    embed.add_field(
        name="🗺️ /channel_mappings",
        value="Show all channel-persona mappings",
        inline=False
    )

    embed.add_field(
        name="📝 /define_persona",
        value="Create a new persona with name, description, personality, and speaking style",
        inline=False
    )

    embed.add_field(
        name="📌 /add_event [persona] [event]",
        value="Add a key memory or event to a persona (e.g., `/add_event doug Jumped from a waterfall`)",
        inline=False
    )

    embed.add_field(
        name="💭 /add_phrase [persona] [phrase]",
        value="Add a catch phrase to a persona",
        inline=False
    )

    embed.add_field(
        name="📋 /list_personas",
        value="Show all available personas",
        inline=False
    )

    embed.add_field(
        name="👁️ /show_persona [name]",
        value="Display detailed information about a specific persona",
        inline=False
    )

    embed.add_field(
        name="📖 /add_memory",
        value="Add a shared memory about the friend group that I'll always know",
        inline=False
    )

    embed.add_field(
        name="📚 /list_memories",
        value="Show all stored group memories",
        inline=False
    )

    embed.add_field(
        name="🔍 /show_memory [id]",
        value="Display details of a specific memory",
        inline=False
    )

    embed.add_field(
        name="🗑️ /remove_memory [id]",
        value="Delete a group memory",
        inline=False
    )

    embed.set_footer(text="I remember conversations, learn friend personalities, and know your shared history!")

    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="status", description="Check bot status and current persona")
async def status(interaction: discord.Interaction):
    """Show current bot status."""
    active_persona = await db.get_active_persona(str(interaction.channel_id))

    embed = discord.Embed(title="Clude the Bard Status", color=0x0099ff)
    embed.add_field(name="Active Persona", value=active_persona or "None (normal mode)", inline=False)
    embed.add_field(name="Model", value=CLAUDE_MODEL, inline=True)
    embed.add_field(name="Max History", value=str(MAX_HISTORY), inline=True)

    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="add_memory", description="Add a shared memory about the friend group")
@app_commands.describe(
    title="Short title for the memory",
    description="Detailed description of the event or fact",
    category="Optional category (e.g., 'High School', 'College', 'Trip')"
)
async def add_memory(interaction: discord.Interaction, title: str, description: str, category: str = None):
    """Add a group memory."""
    await db.add_group_memory(title, description, category)
    category_msg = f" (Category: {category})" if category else ""
    await interaction.response.send_message(f"Added group memory: **{title}**{category_msg}")


@bot.tree.command(name="list_memories", description="List all shared group memories")
async def list_memories(interaction: discord.Interaction):
    """List all group memories."""
    memories = await db.get_all_group_memories()

    if not memories:
        await interaction.response.send_message("No group memories saved yet. Use `/add_memory` to add one!")
        return

    embed = discord.Embed(title="Group Memories", color=0xffaa00)

    for memory in memories[:25]:  # Discord limit of 25 fields
        category_tag = f"[{memory['category']}] " if memory['category'] else ""
        value = memory['description'][:100] + "..." if len(memory['description']) > 100 else memory['description']
        embed.add_field(
            name=f"{memory['id']}. {category_tag}{memory['title']}",
            value=value,
            inline=False
        )

    if len(memories) > 25:
        embed.set_footer(text=f"Showing 25 of {len(memories)} memories")

    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="show_memory", description="Show details of a specific memory")
@app_commands.describe(memory_id="The ID number of the memory")
async def show_memory(interaction: discord.Interaction, memory_id: int):
    """Show a specific group memory."""
    memory = await db.get_group_memory(memory_id)

    if not memory:
        await interaction.response.send_message(f"Memory #{memory_id} not found.")
        return

    embed = discord.Embed(title=memory['title'], color=0xffaa00)
    embed.add_field(name="Description", value=memory['description'], inline=False)

    if memory['category']:
        embed.add_field(name="Category", value=memory['category'], inline=True)

    embed.add_field(name="Added", value=memory['created_at'][:10], inline=True)
    embed.set_footer(text=f"Memory ID: {memory['id']}")

    await interaction.response.send_message(embed=embed)


@bot.tree.command(name="remove_memory", description="Remove a group memory")
@app_commands.describe(memory_id="The ID number of the memory to remove")
async def remove_memory(interaction: discord.Interaction, memory_id: int):
    """Remove a group memory."""
    memory = await db.get_group_memory(memory_id)

    if not memory:
        await interaction.response.send_message(f"Memory #{memory_id} not found.")
        return

    await db.delete_group_memory(memory_id)
    await interaction.response.send_message(f"Removed memory: **{memory['title']}**")


def main():
    """Main entry point."""
    if not DISCORD_TOKEN:
        print("Error: DISCORD_BOT_TOKEN not found in environment variables")
        sys.exit(1)

    if not ANTHROPIC_API_KEY:
        print("Error: ANTHROPIC_API_KEY not found in environment variables")
        sys.exit(1)

    verify_claude_access(anthropic_client, CLAUDE_MODEL)
    bot.run(DISCORD_TOKEN)


if __name__ == "__main__":
    main()
