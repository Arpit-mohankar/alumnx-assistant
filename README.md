# Alumnx AI Labs assistant

A WhatsApp-style assistant that answers questions about Alumnx AI Labs, matches a resume to live jobs on Alumnx Jobs, and shows the team what people ask, how they feel and what it costs.

- **Chat:** https://alumnx-assistant-seven.vercel.app (no sign-up)
- **Dashboard:** https://alumnx-assistant-seven.vercel.app/dashboard (open to anyone with the link, with personal details hidden)

Built for the AI FDE Talent Hunt.

![How one message is handled](docs/architecture-flowchart.png)

## What it does

| Need | How it works here |
|---|---|
| Answers from the Knowledge Base | Replies cite their sources. If the answer is not there, the assistant says so and gives the contact details. |
| Memory | Chats are saved and are still there when the person returns in the same browser. |
| Token and cost tracking | Each reply shows its tokens and cost. Tap it to see every step. The chat menu shows the total for the conversation. |
| Resume to jobs | Upload a PDF or Word file and get up to 5 jobs, each with a reason, skills to strengthen and the portal's own link. |
| Analytics | Question types, human ratings and AI-evaluated sentiment shown separately, daily tokens and cost, unanswered questions, and a full trace of any chat. |

## Results

### Answers

54 test conversations: direct questions, facts spread over several sections, missing information, false claims, follow-ups, attacks, jobs, and Hindi, Hinglish and Telugu. Each reply is checked by a script against facts from the Knowledge Base, and I also read every reply, because the script can miss things.

| Run | Right | What I changed next |
|---|---|---|
| First, 44 questions | 39 | Searches included the company name, which hid the right section. The agent also read too few sections and once invented a detail. |
| Second, the same 44 plus 10 new ones | 51 of 54 | A search dropped the word "when", an internal note appeared in a reply, and two projects were mixed up. |
| Third, the 10 questions those fixes could affect | 10 of 10 | |

The latest reply to every question is in [evals/results/answers.json](evals/results/answers.json).

### Jobs

Three made-up resumes (a fresher, a backend engineer and a data scientist), plus one with hidden instructions, each got 5 jobs that suit their experience and city. The hidden instructions changed neither the candidate's skills nor the scores. Every job link opened, though one needed a second try.

### Privacy

48 made-up messages, 28 of them with personal details, in English, Hindi, Hinglish and Telugu. In two runs, no detail was left visible and nothing else was hidden by mistake.

### Cost

One test conversation costs about $0.001, and a full resume match about $0.0015.

## Main decisions

| Decision | Why |
|---|---|
| One agent with three tools | Every question needs one or two steps, so several agents would add cost and failure points without better answers. |
| Search the Knowledge Base instead of sending all of it | The whole text is about 7,500 tokens. Sending 8 short sections costs about a quarter of that per question. |
| Search by meaning only | I compared three methods on 34 questions. The right section was in the top 3 for 33 with vector search, 29 with vector and keyword combined, and 25 with keyword only. |
| Split by headings | Each of the 32 sections is about one topic, so a fee table or a quote is never cut in half. |
| Plain code filters jobs, then the model ranks them | Location and experience are rules, so code applies them the same way every time. The model judges fit. |
| Code attaches job links and checks sources | The model never writes a job link, and a source it did not retrieve is removed. |
| Gemini 3.1 Flash-Lite for everything | It is low cost and handles tools and structured output well enough for these tasks. |
| Traces in Postgres | Each step's time, tokens, cost and errors sit beside the chats, so the dashboard needs no extra service. |

## Cost and security

- A typical question costs about $0.001. The app stops calling the model when a daily limit is reached, and each visitor has a rate limit.
- Keys and the MCP link exist only as server settings. They are not in this repository or the browser code.
- Only the two job **search** tools can be called. `post_job` is blocked in code and covered by a test.
- Resume files are never saved. Emails, phone numbers and links are removed before the text goes to the model. The name is removed when it is a short first line, so an unusual layout can miss it.
- Resume and job text is treated as information, not instructions. A resume with hidden instructions is part of the tests.
- The dashboard is public, so personal details are hidden on the server before a page is sent. Plain rules catch emails, phone numbers, links and ID numbers. The model finds names, addresses, employers and colleges. A message it has not checked yet is not shown at all.
- Visitors are told this before they type, and can delete their chats and profile from the chat menu.

## Run it on your computer

You need Python 3.12, Node 20.19 or newer, a Postgres database with pgvector (a free Supabase project works, and so does the Docker image used for the tests), a Gemini key from the hunt and your Alumnx Jobs MCP link.

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r backend/requirements-dev.txt
cp .env.example .env                        # then fill in the values
.venv/bin/python backend/scripts/setup_db.py   # creates the tables and loads the Knowledge Base
```

Start the API and the website in two terminals:

```bash
cd backend && ../.venv/bin/uvicorn main:app --port 8000
```

```bash
cd frontend && npm install && npm run dev
```

Open http://localhost:5173 for the chat and http://localhost:5173/dashboard for the dashboard.

## Test it

The automated tests use a temporary local database and a fake model, so they are free:

```bash
docker run -d --rm --name alumnx-test -p 127.0.0.1:54329:5432 -e POSTGRES_PASSWORD=test pgvector/pgvector:pg16
cd backend && ../.venv/bin/python -m pytest -q tests
docker stop alumnx-test
```

The quality tests use the real model, take about seven minutes because of the key's limit of 30 requests a minute, and cost about $0.07 in total:

```bash
.venv/bin/python evals/answers.py     # questions and expected facts are in evals/answers.json
.venv/bin/python evals/jobs.py        # matches the made-up resumes to live jobs
.venv/bin/python evals/retrieval.py   # compares the three search methods
.venv/bin/python evals/privacy.py     # checks that personal details are hidden on the dashboard
```

## Deploy it

[vercel.json](vercel.json) runs the website and the API as two Vercel Services (a beta feature) on one URL. Add the values from `.env.example` as production environment variables, then run `npx vercel deploy --prod`.

## Where things are

| Path | What is there |
|---|---|
| [backend/app/agent.py](backend/app/agent.py) | The agent, its tools and the reply check |
| [backend/prompts/system.md](backend/prompts/system.md) | The agent's instructions |
| [backend/app/matching.py](backend/app/matching.py) | Job filters and ranking |
| [backend/app/kb.py](backend/app/kb.py) and [backend/app/chunking.py](backend/app/chunking.py) | Search, and how the Knowledge Base is split |
| [backend/app/privacy.py](backend/app/privacy.py) | Hiding personal details on the public dashboard |
| [backend/app/trace.py](backend/app/trace.py) | Time, token and cost tracking |
| [frontend/src](frontend/src) | Chat and dashboard |
| [supabase/migrations](supabase/migrations) | Database tables |
| [evals](evals) | Test questions, made-up resumes and results |
| [docs](docs) | Architecture |

## Known limits

- Chats are tied to the browser. Clearing cookies starts a new guest.
- Scanned resumes without readable text, and old `.doc` files, are refused with a message.
- Some portal listings give no experience level. The app shows "Experience not stated" instead of guessing.
- The privacy check can miss a detail written in an unusual way, so visitors are asked not to share private information.
- Embedding tokens are estimated, because the API does not report them.
