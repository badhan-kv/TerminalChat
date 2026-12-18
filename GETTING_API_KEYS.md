# Getting Your Free API Keys

The Gemini section was checked on 2026-12-18; the search section on 2026-07-11 (see Sources at the bottom).

## 1. Gemini API key (Google AI Studio)

1. Go to **aistudio.google.com** and sign in with a Google account.
2. Create an API key. No billing account is needed for the free tier.
3. Paste it into `TerminalChat`'s first-run prompt.

Things to know about the free tier:
- Rate limits are per project, and daily quotas reset at midnight Pacific time. Check your account's numbers in AI Studio; Google does not publish them all.
- Google uses free-tier prompts and replies to improve its products, so don't send sensitive data.

## 2. Web search API key — now using Tavily instead of Brave

We originally planned to use Brave Search, but verification turned up that Brave requires a credit card on file even for its free tier (see comparison table below). We're switching to **Tavily**, which needs no card and is purpose-built for feeding LLMs.

See the "Decision: switching to Tavily" section below for signup steps.

## Search provider comparison (all re-verified against each vendor's own docs)

| Provider | Free allowance | Recurs monthly? | Credit card required? | Notes |
|---|---|---|---|---|
| Brave Search API | $5 credit/mo (~1,000 queries) | Yes | **Yes** | Raw web results |
| Tavily | 1,000 credits/mo | Yes | **No** | Purpose-built for LLM grounding; returns pre-summarized snippets, which is a good fit for feeding straight into an LLM |
| Serper.dev | 2,500 queries | **No — one-time trial, credits expire after 6 months** | No | Real Google SERP data, but not sustainable for ongoing free use once the trial runs out |
| DuckDuckGo scraping | Unlimited | N/A | No | No signup at all, but unofficial/fragile — breaks if DuckDuckGo changes their HTML, and results are less structured |

## Decision: switching to Tavily
Given no-card-required and a recurring (not one-time) monthly allowance, **Tavily** is the best match for the "completely free" goal — better than Brave (needs a card) and Serper (one-time trial only). Updating the spec accordingly:

### Tavily signup steps
1. Go to **tavily.com** and sign up with email or Google/GitHub OAuth — no credit card needed.
2. Your dashboard shows an API key immediately (starts with `tvly-`) — copy it for `TerminalChat`'s first-run prompt.
3. Free tier: 1,000 API credits/month, recurring. Beyond that it's pay-as-you-go at $0.008/credit if you ever choose to add a card — not required to keep using the free allowance.

## Sources
- [Gemini API pricing](https://aistudio.google.com/docs/pricing)
- [Gemini API rate limits](https://aistudio.google.com/docs/rate-limits)
- [Brave Search API pricing](https://api-dashboard.search.brave.com/documentation/pricing)
- [Brave Search API quickstart](https://api-dashboard.search.brave.com/documentation/quickstart)
