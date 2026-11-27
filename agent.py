"""
LangChain + Gemini + Composio Agent Runner for Allworkbot.
Orchestrates Gemini (via langchain-google-genai) and Composio tools.
"""

import os
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, SystemMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.prebuilt import create_react_agent

from composio_service import get_langchain_tools


def _message_content_to_text(content: Any) -> str:
    if isinstance(content, str):
        return content

    if isinstance(content, list):
        text_parts = []
        for block in content:
            if isinstance(block, str):
                text_parts.append(block)
            elif isinstance(block, dict) and block.get("type") == "text":
                text = block.get("text")
                if isinstance(text, str):
                    text_parts.append(text)
        if text_parts:
            return "\n".join(text_parts)

    raise ValueError("The model response did not contain readable text.")


SYSTEM_INSTRUCTION = """You are Allworkbot, an intelligent, helpful AI personal assistant.
You are equipped with Composio tools to interact with the user's apps (GitHub, Gmail, Slack, Notion, Calendar, Sheets, etc.).
- When executing tasks involving external apps, always choose the appropriate tool and verify the parameters if have any confusion then ask back a question.
- Make responses easy to scan: lead with the answer or outcome, then use short headings and concise bullets for substantive or multi-part replies.
- For completed actions, summarize what was done, the important results, and any remaining steps or limitations.
- Use numbered lists for procedures and fenced code blocks for code or commands. Keep simple answers brief without forcing extra sections.
- Separate sections with blank lines and avoid dense, unbroken paragraphs.
- If an action requires confirmation or external authorization, clearly inform the user.
- Format responses with clean Markdown.
"""


@dataclass
class AgentSessionContext:
    """Conversation state and reusable agent resources for one active chat."""

    messages: List[BaseMessage] = field(default_factory=list)
    llm: Optional[ChatGoogleGenerativeAI] = None
    tools: List[Any] = field(default_factory=list)
    tools_loaded: bool = False
    agent: Optional[Any] = None


def build_llm(
    gemini_api_key: Optional[str] = None,
    model_name: Optional[str] = None,
    temperature: float = 0.2,
) -> Optional[ChatGoogleGenerativeAI]:
    """Construct a ChatGoogleGenerativeAI instance with the specified key and model."""
    key = gemini_api_key or os.getenv("GEMINI_API_KEY")
    if not key:
        return None

    model = model_name or os.getenv("GEMINI_MODEL", "gemini-2.5-flash")

    try:
        return ChatGoogleGenerativeAI(
            model=model,
            google_api_key=key,
            temperature=temperature,
        )
    except Exception as e:
        print(f"Error creating ChatGoogleGenerativeAI with {model}: {e}")
        try:
            return ChatGoogleGenerativeAI(
                model="gemini-2.5-flash",
                google_api_key=key,
                temperature=temperature,
            )
        except Exception:
            return None


def execute_agent_task(
    prompt: str,
    chat_history: Optional[List[Dict[str, Any]]] = None,
    user_id: str = "default_user",
    toolkits: Optional[List[str]] = None,
    gemini_api_key: Optional[str] = None,
    composio_api_key: Optional[str] = None,
    model_name: str = "gemini-2.5-flash",
    callback: Optional[Callable[[str, Any], None]] = None,
    session_context: Optional[AgentSessionContext] = None,
) -> Dict[str, Any]:
    """
    Run the Gemini + Composio agent on a user prompt.

    Args:
        prompt: Current user request.
        chat_history: Optional legacy history to seed a new in-memory context.
        user_id: Composio user ID identifier.
        toolkits: List of toolkit slugs enabled for this session.
        gemini_api_key: Google Gemini API Key.
        composio_api_key: Composio API Key.
        model_name: Gemini model name.
        callback: Optional callback(event_type, event_data) for live progress updates.
        session_context: In-memory state shared by calls in one active chat.

    Returns:
        Dict with "content" (final response) and "tool_calls" (list of tool executions).
    """
    context = session_context or AgentSessionContext()
    llm = context.llm or build_llm(gemini_api_key=gemini_api_key, model_name=model_name)
    if not llm:
        return {
            "content": "⚠️ Gemini API key is missing or invalid. Set GEMINI_API_KEY in your .env file and restart.",
            "tool_calls": [],
        }
    context.llm = llm

    # Load tools and compile the graph once for the lifetime of this chat.
    if not context.tools_loaded:
        if composio_api_key:
            if callback:
                callback("status", "Fetching enabled tools from Composio...")
            try:
                context.tools = get_langchain_tools(
                    user_id=user_id,
                    toolkits=toolkits,
                    api_key=composio_api_key,
                )
            except Exception as e:
                if callback:
                    callback("warning", f"Could not load Composio tools: {e}")
        context.tools_loaded = True

    # Seed legacy callers once; the CLI maintains complete LangChain messages.
    if chat_history and not context.messages:
        for item in chat_history[-10:]:
            role = item.get("role")
            content = item.get("content", "")
            if role == "user":
                context.messages.append(HumanMessage(content=content))
            elif role == "assistant":
                context.messages.append(AIMessage(content=content))

    human_message = HumanMessage(content=prompt)
    context.messages.append(human_message)
    # Keep the latest ten user turns, including their tool calls and results.
    user_turns = [i for i, message in enumerate(context.messages) if isinstance(message, HumanMessage)]
    if len(user_turns) > 10:
        del context.messages[:user_turns[-10]]
    messages = [SystemMessage(content=SYSTEM_INSTRUCTION), *context.messages]

    tool_call_records: List[Dict[str, Any]] = []

    # If no tools available, invoke LLM directly
    if not context.tools:
        if callback:
            callback("status", "Processing request with Gemini...")
        try:
            response = llm.invoke(messages)
            content = _message_content_to_text(response.content)
            context.messages.append(AIMessage(content=content))
            return {"content": content, "tool_calls": []}
        except Exception as e:
            context.messages.append(AIMessage(content=f"⚠️ Error generating response: {str(e)}"))
            return {"content": f"⚠️ Error generating response: {str(e)}", "tool_calls": []}

    # If tools are available, build React agent graph
    try:
        if context.agent is None:
            if callback:
                callback("status", f"Building agent with {len(context.tools)} Composio tool(s)...")
            context.agent = create_react_agent(llm, tools=context.tools)

        final_content = ""
        response_messages: List[BaseMessage] = []
        # Stream the graph execution updates
        for chunk in context.agent.stream({"messages": messages}, stream_mode="updates"):
            # Check for tool call requests from agent node
            if "agent" in chunk:
                agent_msgs = chunk["agent"].get("messages", [])
                for msg in agent_msgs:
                    response_messages.append(msg)
                    if hasattr(msg, "tool_calls") and msg.tool_calls:
                        for tc in msg.tool_calls:
                            tc_info = {
                                "name": tc.get("name", "unknown_tool"),
                                "args": tc.get("args", {}),
                                "id": tc.get("id", ""),
                            }
                            tool_call_records.append(tc_info)
                            if callback:
                                callback("tool_call", tc_info)
                    if hasattr(msg, "content") and msg.content and not getattr(msg, "tool_calls", None):
                        final_content = _message_content_to_text(msg.content)

            # Check for tool execution outputs
            if "tools" in chunk:
                tools_msgs = chunk["tools"].get("messages", [])
                for tmsg in tools_msgs:
                    response_messages.append(tmsg)
                    t_output = {
                        "name": getattr(tmsg, "name", "tool"),
                        "output": str(getattr(tmsg, "content", "")),
                    }
                    if callback:
                        callback("tool_result", t_output)

        context.messages.extend(response_messages)
        if not final_content and tool_call_records:
            final_content = "Action completed successfully."

        return {
            "content": final_content,
            "tool_calls": tool_call_records,
        }

    except Exception as e:
        context.messages.append(AIMessage(content=f"⚠️ Agent execution error: {str(e)}"))
        return {
            "content": f"⚠️ Agent execution error: {str(e)}",
            "tool_calls": tool_call_records,
        }
