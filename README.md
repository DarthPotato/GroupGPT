# GroupGPT

A simple chat window for the AI models on your own PC. It does two things:

- **Chat with any model you have in [Ollama](https://ollama.com).** Every chat is saved as a file in a folder, and you can bring in the ones from the Ollama app.
- **Make a model that talks like your friends.** Train one on your own Telegram or Discord chats, one-on-one or a whole group. One model learns everybody, and you pick who answers or let them talk to each other.

You can use either one without the other. Everything runs on your PC, and your messages are never uploaded.

<img src="pictures/home.png" width="270" alt="The start screen"> <img src="pictures/chat.png" width="250" alt="The chat window with made-up messages"> <img src="pictures/setup.png" width="260" alt="The setup window">

*The people and messages in these pictures are made up.*

## Start it

1. Press the green **Code** button on this page, then *Download ZIP*.
2. Right-click the file, *Extract All*.
3. Open the new folder and double-click **`Start GroupGPT.bat`**.

If Python or Ollama is missing, it offers to download them from their official sites and install them. Windows may warn you about the file because it isn't signed: *More info*, then *Run anyway*. You can read everything it does in this repository.

## Chat with a model

Press *Start chatting*, pick a model at the top and type. This works on any Windows PC that can run Ollama, no special graphics card needed for small models.

- **Chats** lists everything you've saved. *Bring in chats from Ollama* copies the ones from the Ollama app, which keeps its own.
- **Options** has instructions for the model, how random it is, and how much of the chat it remembers.
- Shift+Enter makes a new line. Right-click a message to copy it.

## Make a model from your chats

### Ask your friends first

You are making something that talks like a real person, from messages they sent you privately. Get their OK. You can leave anyone out: the model still reads their messages so the replies make sense, but it isn't trained to write as them or to repeat them.

Don't share the trained model, and don't pass its messages off as real ones. It can repeat things people actually said, and it also makes things up.

### What you need

| | |
|---|---|
| System | Windows 10 or 11 |
| Graphics card | NVIDIA RTX 30 series or newer, 10 GB. 8 GB might work but is untested |
| Memory | 24 GB tested, 16 GB might work |
| Disk | About 75 GB free while it works, 40 GB after, 10 GB after *Free up space* |
| Messages | At least 5,000 per person, more is better |

### Steps

Press *Set it up* on the start screen. The window takes you through it:

1. **Add your chats.** They have to be exported as **JSON**, not HTML. Add as many files and folders as you like: they all train one model together, so leave out any chat you don't want in it. Export them like this:
   - **Telegram Desktop** (not the phone app): open the chat, three dots, *Export chat history*, change the format from HTML to *JSON*.
   - **Discord:** use [DiscordChatExporter](https://github.com/Tyrrrz/DiscordChatExporter) and pick *JSON*. Using it with your own account's token is against Discord's rules and could get the account banned. A bot in a server you run is the allowed way.
2. **Say who is who,** and who the model should imitate. The names are already filled in from the exports.
3. **Press Train.** It takes out private info and lets you look at what it will learn. Then it downloads what it needs, trains, and adds the model to Ollama. You can stop and carry on later. About 120,000 messages took just over an hour on an RTX 3080, plus the downloads the first time.
4. **Press Start chatting.** From then on GroupGPT opens the chat directly.

To train again with new chats, press *Add chats or train again* on the start screen.

Prefer a terminal? Install Python 3.12 and [Ollama](https://ollama.com), put the exports in a folder called `exports` and use `python run.py`, then `python chat.py`.

## What stays on your disk

| | Size | |
|---|---|---|
| Your chats, the training set, `config.json` | small | always kept |
| `work/runs/model` | 0.5 GB | what the model learned, on its own |
| `work/export/*.gguf` | 5 GB | the finished model as one file |
| Ollama's copy of it | 5 GB | the one you chat with |
| Training software and base models | 30 GB | only needed to train. *Free up space* removes them |

Training again always starts from the base model and reads all your chats, so nothing old gets mixed in. The model before it is kept as `previous.gguf`.

## How the training works

Every chat is turned into the same plain script, for one-on-one and group chats alike:

```
[Telegram group | 2026 | Alex, Jordan, Sam]
Alex: yo is anyone free tonight
Sam: depends
```

The model learns to continue that script. When you chat, the app writes your line, adds `Sam:`, and lets the model finish it. There is no system prompt, because the base model doesn't follow instructions. Instead it sees a short made-up example chat first, so it learns to answer what was asked.

The app also writes six versions of each reply and keeps the least repetitive one, and corrects quotes the model remembers wrong.

| File | What it does |
|---|---|
| `Start GroupGPT.bat`, `install_python.ps1` | Installs Python if needed, then opens GroupGPT |
| `GroupGPT.pyw` | Opens the window you used last |
| `home.py`, `model_window.py`, `setup_window.py`, `chat_window.py`, `ui.py` | The windows, and what they share |
| `model_chat.py` | Chats with any Ollama model, saves them, brings in the Ollama app's chats |
| `run.py` | Runs all the steps |
| `people.py` | Imports chats and finds everyone in them |
| `prepare.py` | Turns the exports into training data and removes private info |
| `train.py` | Trains (QLoRA on Ministral 3 8B Base) |
| `export.py` | Builds the finished model file for Ollama |
| `chat.py` | Writes the replies, also works in a terminal |

## Private info

`prepare.py` removes emails, phone numbers, street addresses, card numbers, API keys, links and things that look like passwords. It will miss some, especially outside the US. Look at the examples before you start the training. `dataset/redactions.csv` lists where something was removed, but not what it was.

`.gitignore` blocks everything except the code, so chats and models can't be uploaded by accident. Leave it that way if you fork this.

## What to expect

It gets the tone right more often than the facts. It contradicts itself, forgets anything beyond the recent conversation, and can't see pictures or open links.

## Similar projects

[WeClone](https://github.com/xming521/WeClone) is bigger and made for cloning yourself. [ai-clone-whatsapp](https://github.com/kinggongzilla/ai-clone-whatsapp) does the same for WhatsApp.

## License

MIT. The base model, Ministral 3 8B, is Apache 2.0 and is downloaded separately.
