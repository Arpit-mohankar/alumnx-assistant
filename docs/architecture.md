# Agent architecture

![Flowchart of one message, from request check through Knowledge Base search and job tools to the saved analytics](architecture-flowchart.png)

A formatted version with chunking, cost and the main decisions is in [architecture.pdf](architecture.pdf). The draft agent instructions are in [system.md](../backend/prompts/system.md).

## Before any chat

The Knowledge Base is split by headings into 32 chunks ([chunking.py](../backend/app/chunking.py)). Each chunk is embedded once and stored in Supabase with pgvector.

## One message, start to finish

1. The API checks the guest cookie, rate limit and daily budget.
2. If a resume is attached, the app extracts its text, removes contact details, and Gemini 3.1 Flash-Lite turns it into a short profile. The file is not saved.
3. The agent picks a tool: search_kb, search_jobs or recommend_jobs.
4. search_kb finds the 8 closest chunks by meaning (vector search). If they don't hold the answer, the agent searches once more, then says it is not in the Knowledge Base.
5. Job tools search the Alumnx portal through MCP. The app removes duplicates, filters on location and experience, and ranks what is left.
6. The app drops citations that were not retrieved and attaches the portal's own job links.
7. The reply appears in the chat. Flash-Lite then labels the question type and sentiment, and flags unanswered questions.
8. Messages, feedback and a trace of every step (time, tokens, cost, errors) are saved in Postgres for the dashboard.
