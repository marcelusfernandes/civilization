"""Format OASIS log activity as graph evidence."""

from dataclasses import dataclass
from typing import Any, Dict


@dataclass
class AgentActivity:
    """An action recorded by a simulation platform."""

    platform: str
    agent_id: int
    agent_name: str
    action_type: str
    action_args: Dict[str, Any]
    round_num: int
    timestamp: str

    def to_episode_text(self) -> str:
        descriptions = {
            "CREATE_POST": self._describe_create_post,
            "LIKE_POST": lambda: self._describe_post("Liked"),
            "DISLIKE_POST": lambda: self._describe_post("Disliked"),
            "REPOST": lambda: self._describe_original_post("Reposted"),
            "QUOTE_POST": self._describe_quote_post,
            "FOLLOW": lambda: self._describe_user("Followed"),
            "CREATE_COMMENT": self._describe_create_comment,
            "LIKE_COMMENT": lambda: self._describe_comment("Liked"),
            "DISLIKE_COMMENT": lambda: self._describe_comment("Disliked"),
            "SEARCH_POSTS": self._describe_search_posts,
            "SEARCH_USER": self._describe_search_user,
            "MUTE": lambda: self._describe_user("Muted"),
        }
        describe = descriptions.get(self.action_type)
        description = describe() if describe else f"Performed the {self.action_type} action."

        # Include the source timestamp so temporal extraction can distinguish
        # events processed in the same batch.
        return f"[{self.timestamp}] [{self.platform} round {self.round_num}] {self.agent_name}: {description}"

    def _describe_create_post(self) -> str:
        content = self.action_args.get("content")
        return f'Published a post: "{content}"' if content else "Published a post."

    @staticmethod
    def _describe_target(verb, kind, content, author):
        target = f"{author}'s {kind}" if author else f"a {kind}"
        return f'{verb} {target}: "{content}"' if content else f"{verb} {target}."

    def _describe_post(self, verb: str) -> str:
        return self._describe_target(
            verb, "post", self.action_args.get("post_content"), self.action_args.get("post_author_name"),
        )

    def _describe_original_post(self, verb: str) -> str:
        return self._describe_target(
            verb, "post", self.action_args.get("original_content"), self.action_args.get("original_author_name"),
        )

    def _describe_quote_post(self) -> str:
        description = self._describe_original_post("Quoted")
        quote = self.action_args.get("quote_content") or self.action_args.get("content")
        return f'{description.removesuffix(".")} and added: "{quote}"' if quote else description

    def _describe_user(self, verb: str) -> str:
        target = self.action_args.get("target_user_name")
        return f'{verb} the user "{target}".' if target else f"{verb} a user."

    def _describe_create_comment(self) -> str:
        content = self.action_args.get("content")
        if not content:
            return "Posted a comment."
        post = self.action_args.get("post_content")
        author = self.action_args.get("post_author_name")
        target = f" on {author}'s post" if author else " on the post" if post else ""
        if post:
            target += f' "{post}"'
        return f'Commented{target}: "{content}"'

    def _describe_comment(self, verb: str) -> str:
        return self._describe_target(
            verb, "comment", self.action_args.get("comment_content"), self.action_args.get("comment_author_name"),
        )

    def _describe_search_posts(self) -> str:
        query = self.action_args.get("query") or self.action_args.get("keyword")
        return f'Searched posts for "{query}".' if query else "Searched posts."

    def _describe_search_user(self) -> str:
        query = self.action_args.get("query") or self.action_args.get("username")
        return f'Searched for the user "{query}".' if query else "Searched for users."
