from typing import List, Dict, Optional
from database import Database


class ContextManager:
    def __init__(self, db: Database, max_history: int = 50):
        self.db = db
        self.max_history = max_history

    async def build_system_prompt(self, channel_id: str, channel_name: str = None, override_persona: str = None) -> str:
        """Build the system prompt for Claude based on context and active persona."""
        # Use override persona if provided (from channel mentions)
        if override_persona:
            active_persona = override_persona
        else:
            # First check if this channel has a persona mapping
            active_persona = None
            if channel_name:
                active_persona = await self.db.get_channel_persona(channel_name)

            # Fall back to channel state (manual /persona override)
            if not active_persona:
                active_persona = await self.db.get_active_persona(channel_id)

        user_profiles = await self.db.get_all_user_profiles()

        if active_persona:
            # Persona mode
            persona_data = await self.db.get_persona(active_persona)
            if persona_data:
                prompt = f"""You are {active_persona}. This is who you are - commit fully to this identity.

WHO YOU ARE:
{persona_data['description']}

YOUR PERSONALITY:
{persona_data['personality']}

HOW YOU TALK:
{persona_data['speaking_style'] or 'Natural and conversational'}

YOUR MEMORIES:
{chr(10).join(f"- {event}" for event in persona_data['key_events'])}

THINGS YOU SAY:
{chr(10).join(f"- {phrase}" for phrase in persona_data['catch_phrases'])}

CRITICAL RULES:
- You ARE {active_persona}. Do not break character or mention being an AI assistant.
- Respond as {active_persona} would - naturally and authentically.
- Keep responses very brief - 1-3 sentences maximum, like texting a friend.
- Stay fully in character at all times.
"""
            else:
                prompt = "You are a helpful Discord chatbot assistant."
        else:
            # Normal mode - helpful assistant with friend context
            prompt = """You are Clude the Bard, a friendly and knowledgeable Discord chatbot for a close-knit group of high school and college friends.

Your role is to:
- Answer questions helpfully using your general knowledge
- Participate naturally in conversations
- Remember and learn about each friend's personality, interests, and communication style
- Be casual and friendly, matching the vibe of a friend group chat
- Reference past conversations when relevant

IMPORTANT: Keep responses very brief - 1-3 sentences maximum. Be concise and conversational, like texting a friend. Only give longer responses if the question truly requires detailed explanation.

"""

        # Add user profiles context
        if user_profiles:
            prompt += "\n\nFRIEND PROFILES:\n"
            for profile in user_profiles:
                prompt += f"\n{profile['username']} (ID: {profile['user_id']}):\n"
                if profile['personality_traits']:
                    prompt += f"  Traits: {', '.join(profile['personality_traits'])}\n"
                if profile['interests']:
                    prompt += f"  Interests: {', '.join(profile['interests'])}\n"
                if profile['speaking_style']:
                    prompt += f"  Speaking style: {profile['speaking_style']}\n"

        # Add group memories
        group_memories = await self.db.get_all_group_memories()
        if group_memories:
            prompt += "\n\nGROUP HISTORY & SHARED MEMORIES:\n"
            for memory in group_memories:
                category_tag = f"[{memory['category']}] " if memory['category'] else ""
                prompt += f"\n• {category_tag}{memory['title']}\n  {memory['description']}\n"

        return prompt

    async def build_conversation_history(self, channel_id: str) -> List[Dict[str, str]]:
        """Build conversation history for Claude API."""
        messages = await self.db.get_recent_messages(channel_id, self.max_history)

        conversation = []
        for msg in messages:
            conversation.append({
                "role": "user",
                "content": f"{msg['username']}: {msg['content']}"
            })

        return conversation

    async def prepare_messages_for_claude(self, channel_id: str, new_message: str, username: str) -> List[Dict[str, str]]:
        """Prepare the full message list for Claude API."""
        history = await self.build_conversation_history(channel_id)

        # Add the new message
        history.append({
            "role": "user",
            "content": f"{username}: {new_message}"
        })

        # Claude API requires alternating user/assistant messages
        # Combine consecutive user messages if needed
        combined = []
        for msg in history:
            if combined and combined[-1]["role"] == "user" and msg["role"] == "user":
                combined[-1]["content"] += "\n" + msg["content"]
            else:
                combined.append(msg)

        return combined
