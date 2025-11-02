# Clude the Bard

A Discord chatbot powered by Claude AI that remembers conversations, learns friend personalities, and can take on custom personas.

## Features

- **Conversational Memory**: Remembers recent conversations in each channel
- **Friend Profiles**: Learns and tracks personality traits of each friend
- **Custom Personas**: Define personas (like your friend Chet) with memories, speaking style, and catch phrases
- **Channel-Based Personas**: Automatically activate personas based on which channel you're in
- **Channel Mention Triggers**: Mention a persona-mapped channel from anywhere to invoke that persona
- **Group Memories**: Store shared memories about your friend group that the bot always remembers
- **Slash Commands**: Easy-to-use Discord commands for persona management

## Setup

### Prerequisites

- Python 3.11+
- Discord Bot Token (from https://discord.com/developers/applications)
- Anthropic API Key
- AWS CLI configured (for deployment)

### Local Development

1. Install dependencies:
```bash
pip install -r requirements.txt
```

2. Create `.env` file from example:
```bash
cp .env.example .env
```

3. Edit `.env` and add your API keys:
```
DISCORD_BOT_TOKEN=your_token_here
ANTHROPIC_API_KEY=your_key_here
```

4. Run the bot:
```bash
python bot.py
```

### AWS Deployment

1. Ensure `.env` file is configured with your API keys

2. Make scripts executable:
```bash
chmod +x deploy.sh update.sh
```

3. Deploy to AWS:
```bash
./deploy.sh
```

4. Update deployed bot:
```bash
./update.sh
```

## Discord Commands

### Basic Commands

- **Mention the bot** - Just mention @cludethebard in a message to chat
- `/help` - Show comprehensive help documentation
- `/status` - Check current bot status and active persona

### Persona Management

- `/persona [name] [#channel]` - Map a channel to a persona (e.g., `/persona chet #chet-does-crazy-things`)
- `/persona off [#channel]` - Remove persona mapping from a channel
- `/channel_mappings` - Show all channel-persona mappings
- `/define_persona` - Create a new persona with name, description, personality, and speaking style
- `/add_event [persona] [event]` - Add a key memory/event to a persona
- `/add_phrase [persona] [phrase]` - Add a catch phrase to a persona
- `/list_personas` - Show all available personas
- `/show_persona [name]` - Display details of a specific persona

### Group Memory Management

- `/add_memory` - Add a shared memory about the friend group
- `/list_memories` - Show all stored group memories
- `/show_memory [id]` - Display details of a specific memory
- `/remove_memory [id]` - Delete a group memory

### Example: Creating Chet Persona with Channel Mapping

#### Step 1: Define the Persona

```
/define_persona
  name: Chet
  description: Our wild friend from high school who isn't in the chat
  personality: Adventurous, fearless, loves doing crazy stunts, creative and spontaneous
  speaking_style: Enthusiastic, uses lots of exclamations, talks about adventures

/add_event persona:Chet event:Jumped from a waterfall into a pool

/add_event persona:Chet event:Made a fake mustache out of his own hair

/add_phrase persona:Chet phrase:Let's do something crazy!
```

#### Step 2: Map Chet to a Channel

```
/persona chet #chet-does-crazy-things
```

Now whenever you @ the bot in #chet-does-crazy-things, it will automatically respond as Chet!

#### Step 3: Invoke Chet from Any Channel

You can also mention the channel from anywhere to invoke Chet:

```
From #general:
"Hey @cludethebard #chet-does-crazy-things what do you think of skydiving?"

The bot will respond as Chet, even though you're in #general!
```

#### How Persona Priority Works

1. **Channel mentions** (highest priority) - If you mention #chet-does-crazy-things, the bot becomes Chet
2. **Current channel mapping** - If you're in #chet-does-crazy-things, the bot is Chet
3. **Normal mode** - Default friendly assistant personality

## Architecture

- **bot.py** - Main Discord bot with event handlers and commands
- **database.py** - SQLite database management for messages, profiles, and personas
- **context_manager.py** - Builds context and prompts for Claude API
- **deploy.sh** - AWS deployment script
- **update.sh** - Update deployed instance

## Database Schema

- **messages** - Conversation history per channel
- **user_profiles** - Learned personality traits for each user
- **personas** - Custom persona definitions with memories, speaking style, and catch phrases
- **channel_state** - Manual persona overrides per channel (deprecated in favor of mappings)
- **channel_persona_mappings** - Automatic channel-to-persona mappings
- **group_memories** - Shared memories about the friend group

## Future Enhancements

- Vector embeddings for semantic memory search
- Voice channel integration
- Image generation for personas
- Multi-server support
- Web dashboard for persona management

## Security Notes

- Never commit `.env` file or API keys
- Keep `.pem` key files secure
- Database contains conversation history - protect accordingly
