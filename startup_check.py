"""Fail fast at startup if the Anthropic key or model is wrong.

A bot that exits here never stays up, so the deploy health check marks the deploy failed and
rolls back, instead of reporting success while every reply errors. Outages and rate limits only
warn: they are not configuration mistakes, and the bot should still start.
"""
import sys

import anthropic


def verify_claude_access(client: anthropic.Anthropic, model: str) -> None:
    try:
        client.models.retrieve(model)
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError) as e:
        print(f"Error: the Anthropic API rejected ANTHROPIC_API_KEY ({e.status_code}). Check the key.")
        sys.exit(1)
    except anthropic.NotFoundError:
        print(f"Error: CLAUDE_MODEL '{model}' was not found or this key can't use it.")
        sys.exit(1)
    except (anthropic.APIConnectionError, anthropic.RateLimitError, anthropic.InternalServerError) as e:
        print(f"Warning: couldn't verify Claude access at startup ({type(e).__name__}); starting anyway.")
    else:
        print(f"Claude access verified for model {model}")
