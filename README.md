# Clyde the Bard

A Discord chatbot powered by Claude AI that remembers conversations, learns friend personalities, and can take on custom personas.

## Features

- **Conversational Memory**: Remembers recent conversations in each channel
- **Friend Profiles**: Learns and tracks personality traits of each friend
- **Custom Personas**: Define personas (like your friend Doug) with memories, speaking style, and catch phrases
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

- **Mention the bot** - Just mention @ClydeTheBard in a message to chat

### Persona Management

- `/persona [name]` - Activate a persona (e.g., `/persona doug`)
- `/persona off` - Deactivate persona and return to normal mode
- `/define_persona` - Create a new persona with name, description, personality, and speaking style
- `/add_event [persona] [event]` - Add a key memory/event to a persona
- `/add_phrase [persona] [phrase]` - Add a catch phrase to a persona
- `/list_personas` - Show all available personas
- `/show_persona [name]` - Display details of a specific persona
- `/status` - Check current bot status and active persona

### Example: Creating Doug Persona

```
/define_persona
  name: Doug
  description: Our wild friend from high school who isn't in the chat
  personality: Adventurous, fearless, loves doing crazy stunts, creative and spontaneous
  speaking_style: Enthusiastic, uses lots of exclamations, talks about adventures

/add_event persona:Doug event:Jumped from a waterfall into a pool

/add_event persona:Doug event:Made a fake mustache out of his own hair

/add_phrase persona:Doug phrase:Let's do something crazy!

/persona doug
```

Now the bot will respond as Doug!

## Architecture

- **bot.py** - Main Discord bot with event handlers and commands
- **database.py** - SQLite database management for messages, profiles, and personas
- **context_manager.py** - Builds context and prompts for Claude API
- **deploy.sh** - AWS deployment script
- **update.sh** - Update deployed instance

## Database Schema

- **messages** - Conversation history per channel
- **user_profiles** - Learned personality traits for each user
- **personas** - Custom persona definitions
- **channel_state** - Active persona per channel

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
