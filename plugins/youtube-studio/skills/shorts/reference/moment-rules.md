# How to choose Shorts moments

The channel (aklilu.co) is in Tigrinya. It teaches business and entrepreneurship, and also
explains news that matters to the Eritrean and Ethiopian diaspora: migration and asylum
rules, deportation plans, life in Europe and North America. Viewers want to start or grow a
business, move from employee to owner, or understand what a new rule means for them.

For news and migration videos, strong moments are: the clear answer to "does this affect
me?", a surprising fact with a number, a short history that explains the news, and
practical "what you should do now" advice. Keep facts exact; never cut a sentence so that
the meaning changes (e.g. dropping "only if your appeal was rejected").

## What makes a strong moment
Pick 5-10 moments. Rank by these, strongest first:

1. **Strong hook in the first sentence.** A surprising claim, a myth busted ("most people
   think X, but..."), a direct question to the viewer, or a bold promise.
2. **Stands alone.** Someone who never saw the full video understands it. No "as I said
   earlier", no dangling "this" or "that" without context.
3. **One clear idea or lesson**, ideally with a concrete example, number or story.
4. **Ends cleanly**, on a conclusion, punchline or call to action, not mid-thought.
5. **Emotion or energy:** motivation, a personal story, a strong opinion.

Avoid: greetings and intros, "subscribe" requests, sponsor parts, lists that need the
previous part, and moments that only make sense with something shown on screen.

## Rules the script checks
- Use whole sentences: `start_sentence` and `end_sentence` are the sentence numbers from
  `transcript.txt`. The script cuts just before the first word and just after the last.
- Length 30-60 seconds (`SHORTS_MAX_SECONDS`, default 60). Under 30 is allowed with a
  warning, under 15 is refused.
- Moments may overlap, but prefer different parts of the video.

## Writing the fields
- `title`: Tigrinya, max 60 characters, curiosity or benefit ("ንግዲ ብዘይ ብዙሕ ገንዘብ").
  No clickbait that the clip doesn't deliver.
- `hook`: the opening line, copied or shortened from the first sentence.
- `reason`: one short English line for the client: why this moment works.
- `description`: 1-2 Tigrinya sentences. The upload agent adds links later.
- `hashtags`: 3-5, always `#Shorts` first, then `#Tigrinya` and topic tags
  (`#Business`, `#Entrepreneur`, `#Money`, `#Motivation`).

Read the transcript in chunks. Keep a short list of candidates as you go, then pick the
best 5-10 at the end so the set covers different topics.
