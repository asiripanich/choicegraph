# Connect your AI assistant

**Connect it once, and it reaches every project that you have open in choicegraph on your computer.** It works with the Claude desktop app, Claude Code, an
editor or any other AI assistant that speaks the [Model Context Protocol](https://modelcontextprotocol.io).

```{raw} html
:file: _generated/showcase/video-connect-to-ai.html
```

## Connect it

You do this once, for all your projects. Install one more package, and start the app:

```console
$ pip install "choicegraph[mcp]"
$ choicegraph ui --mcp myregion
```

It opens on **Project › Connect to AI**, which ticks each step once it is done:

![The page Connect to AI: three numbered steps for the Claude desktop app. The first, choicegraph is in Claude’s settings, is ticked](ui-connect-to-ai.png)

| You use | What you do, once | It works |
| --- | --- | --- |
| The Claude desktop app | press **Connect**, then quit Claude and open it again | with every project that is open in choicegraph |
| Another assistant, such as Claude Code or an editor | add the address on the page as an MCP server by URL | the same, while the switch on the page is on |

Your project needs its [inputs](models/inputs.md) in place, as for any run.

<details>
<summary>What Connect writes, and who can reach the address</summary>

- **Connect** adds one entry to the settings file of the Claude desktop app. Your other entries stay, and a copy of the file is kept beside it. Entries that connect one project each go, as the AI would see every tool twice. **Disconnect** takes the entry out.
- **The address** is the same each time, and for all projects. Only programs on this computer can reach it, and only with the key in it, so keep it to yourself. **Make a new address** ends the old one.
- **It stops with the app.** With several apps open, another one that has the switch on takes over. If another program has the port, choicegraph says so and doesn't move by itself.
- Without `--mcp`, a switch on the page does the same.

</details>

<details>
<summary>By hand, or for one project alone</summary>

Type `choicegraph mcp` in a terminal. It prints what to paste, with the paths of your computer filled in. With a folder, it connects that
project alone, and the AI can use it while the app is closed:

```console
$ choicegraph mcp myregion
```

</details>

Then [ask what a change would do](ai-chat.md), or [let it guide you in the app](ai-chat-guide.md).

## Several projects

Open each in choicegraph. There is nothing more to connect:

![One chat and one connection, which reaches every project that is open. You ask what happens in brisbane if transit costs half as much, and the connection asks brisbane alone. Every answer starts with the name of its project](_static/chat-projects.svg)

| You ask | The AI |
| --- | --- |
| In brisbane, what if transit cost half as much? | runs that project only |
| What am I looking at? | answers for the project that you looked at last |
| Try the same in both | runs one after the other, and compares the changes |
| What if transit cost half as much? | asks which project you mean, as it writes and runs something |

<details>
<summary>What it reaches, and names</summary>

- **It reaches what is open, and only that.** A project that you open later is there at once. Once you stop choicegraph, the AI can't reach its projects any more.
- **Every answer and every chart has the name of its project**, the one that the app shows.
- **What the AI may read beyond totals** is a setting of [each project](ai-chat-sees.md#the-household-on-your-screen).
- **Runs share the memory of your computer**, so the AI is told to run one project at a time.

</details>

## Where the chart shows

The chart needs an AI assistant that supports [MCP Apps](https://github.com/modelcontextprotocol/ext-apps), a newer part of the protocol.
Others get the same numbers as text.

<details>
<summary>Which assistants show it</summary>

| | What you see |
| --- | --- |
| An AI assistant with MCP Apps, such as VS Code with GitHub Copilot, Cursor or Goose | choicegraph's own chart and map, in the chat |
| The Claude desktop app | the same chart. If it is missing, update the app: some older versions [left it out](https://github.com/anthropics/claude-ai-mcp/issues/1243) of an ordinary chat |
| A terminal, such as Claude Code, and every other assistant | the same numbers as text |

Which AI assistants support it changes often, and choicegraph's chart has not been tried in each of them. Where there is no chart, ask the AI to draw one: choicegraph's answer tells
it how, with a dot and a range for each change, so it means the same everywhere. In place of a map, it can open the app.

</details>
