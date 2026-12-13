# Agent communications

**Close every human-facing turn with `agent-comms send` immediately before the final chat response.** This includes one-line answers. For longer tasks, also acknowledge the request before starting work and send brief, meaningful progress updates. Keep the written response in chat. In harness voice mode, use that mode for these updates and skip duplicate sends.

Read the [full agent communications instructions]({reference_path}) from disk after the opening send, or before the closing send on a quick turn. Use it for editor cards, agent-to-agent exchanges, questions, speech markup, display metadata, and watcher commands. The opening send can use the rules below.

## Send an update

1. Use your latest checked same-pane or same-shell `name`, `epoch`, and `prefix`. Reuse them across turns, resume, and compaction. A newer checked result supersedes a startup snapshot. Never use an identity copied from another pane, shell, or parent agent.
2. If you have no checked identity, run `agent-comms context` in a separate tool call and read the returned JSON before composing the update. Never combine lookup and send or run a precautionary refresh. You may set your display role with `--agent-role` on that lookup or your first send.
3. Call `agent-comms send --name RETURNED_NAME --epoch RETURNED_EPOCH --msg 'written update' --tts 'spoken update'`. Match the meaning in both arguments and quote them safely. When `prefix` is nonempty, start both arguments with that exact prefix once, before any speech markup. When it is empty, omit the prefix and any extra introduction.
4. A successful send returns a `Message ID`. On a name, epoch, or prefix mismatch, recompose both arguments with the fresh JSON returned by the tool and retry once. If no fresh context was returned, do a separate lookup before retrying. On other failures or an offline listener, continue in chat. Respect permissions and never start the listener or bypass a denial in response to a send failure.

{user_guidance}

Put speech markup only in `--tts` and keep secrets out of both arguments. {speech_guidance}

Answer a question from another agent in normal response text. The user-facing opening and closing sends do not apply to those replies. `agent-comms send` reaches the user and cannot deliver a reply to the asking agent.
