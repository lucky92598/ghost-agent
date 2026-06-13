"""
Ghost Agent — agentic loop (ReAct-style tool-use).

The loop:
  1. Send messages + tool schemas to LLM
  2. If response has tool_calls → execute each tool → append results → goto 1
  3. If finish_reason == 'stop' → return final assistant message
  4. Abort if max_iterations exceeded
"""
import json
from typing import Callable, Dict, List, Optional

from ghost.llm import LLMError, LLMResponse, Message, OpenAICompatibleProvider
from ghost.tools import call_tool, get_tool_schemas


class AgentSession:
    """Stateful conversation session."""

    def __init__(
        self,
        provider: OpenAICompatibleProvider,
        system_prompt: str,
        max_iterations: int = 20,
        enable_tools: bool = True,
    ):
        self.provider = provider
        self.system_prompt = system_prompt
        self.max_iterations = max_iterations
        self.enable_tools = enable_tools
        self.messages: List[Message] = []
        self._reset_system()

    def _reset_system(self) -> None:
        """(Re)insert the system prompt at the front."""
        if self.messages and self.messages[0].role == "system":
            self.messages[0].content = self.system_prompt
        else:
            self.messages.insert(0, Message("system", self.system_prompt))

    def clear(self) -> None:
        self.messages = []
        self._reset_system()

    def run_turn(
        self,
        user_input: str,
        stream_callback: Optional[Callable[[str], None]] = None,
        tool_callback: Optional[Callable[[str, Dict, str], None]] = None,
    ) -> str:
        """
        Process one user turn.  Returns the final assistant text.

        stream_callback(token: str | None):
            Called with each streamed token (None signals end of stream).

        tool_callback(tool_name: str, args: Dict, result: str):
            Called whenever a tool is executed.
        """
        self.messages.append(Message("user", user_input))
        tools = get_tool_schemas() if self.enable_tools else None

        for iteration in range(self.max_iterations):
            try:
                response: LLMResponse = self.provider.complete(
                    messages=self.messages,
                    tools=tools,
                    stream_callback=stream_callback,
                )
            except LLMError as exc:
                error_msg = f"[LLM error: {exc}]"
                self.messages.append(Message("assistant", error_msg))
                return error_msg

            # Append assistant message
            assistant_msg = Message(
                role="assistant",
                content=response.content,
                tool_calls=response.tool_calls if response.tool_calls else None,
            )
            self.messages.append(assistant_msg)

            # No tool calls → we're done
            if not response.tool_calls:
                return response.content

            # Execute tool calls
            for tc in response.tool_calls:
                tc_id = tc.get("id", f"call_{iteration}")
                fn_name = tc.get("function", {}).get("name", "")
                raw_args = tc.get("function", {}).get("arguments", "{}")

                try:
                    args = json.loads(raw_args) if raw_args else {}
                except json.JSONDecodeError:
                    args = {}

                result = call_tool(fn_name, args)

                if tool_callback:
                    tool_callback(fn_name, args, result)

                self.messages.append(
                    Message(
                        role="tool",
                        content=result,
                        tool_call_id=tc_id,
                        name=fn_name,
                    )
                )

        # Exceeded max iterations — ask LLM for a final answer
        self.messages.append(
            Message(
                "user",
                "[System: max iterations reached. Please summarize what you found so far.]",
            )
        )
        try:
            final: LLMResponse = self.provider.complete(
                messages=self.messages,
                tools=None,
                stream_callback=stream_callback,
            )
            self.messages.append(Message("assistant", final.content))
            return final.content
        except LLMError as exc:
            return f"[Agent stopped after {self.max_iterations} iterations. Last error: {exc}]"
