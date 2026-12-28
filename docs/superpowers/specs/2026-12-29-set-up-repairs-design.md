# Set up that repairs itself

Approved 2026-12-29. For people who add an agent from GitHub or a folder and do not want to repair it by hand.

**Goal.** One press on **Set up** ends in an agent that works, or in one clear thing that only the person can do.
**Not a goal.** A knowledge graph or memory of the code: the code of an agent is small (about 10,000 tokens for one of 12 files). What costs is the same conversation sent again with every step.
**Must not happen.** The agent itself changes without **Save**. Money is spent without a limit. A key is asked for that is not needed.

## Approaches

1. **A job in the service, each try a new conversation** (chosen). Few tokens, and it goes on when the page is closed.
2. One long conversation: simplest, but this is what used 3.3 million tokens.
3. On the page, as `web/src/lib/improve.ts` does for tests: it ends when the page is closed, and people use this from a phone.

## What happens

1. **Set up** installs and loads the agent. When it loads, or only values are missing, that is all: no model is asked.
2. Otherwise the coding agent of **Ask** gets the problem and works in its copy. Then the copy is loaded. At most 3 tries, each in a new conversation that is told: the problem
   now, where it is, which files were changed already, and the problems of the tries before.
3. It ends when the copy loads (or only values are missing); when a problem comes back that was there before; when nothing was changed; when the coding agent asks
   something; after 3 tries; when the limit in money is reached (0.10 US dollars, which the person can change); or by **Stop**.
4. Repaired: "It works now", the files, the cost, **See changes** and **Save**. Save puts the changes into the agent and loads it, without another repair.
5. Not repaired: the problem and why it stopped, with **Repair** (opens Ask) and **Try again**, as before.

When no coding agent is there, it stays as before: the problem and **Try again**. A cost that nobody knows (a subscription) does not count, so there only the tries limit it.
The job is kept in memory. After a restart of the service the agent is still not set up, and what the coding agent changed is still in its copy.

## Left to the builder

Names, the look of the small parts, the words of the request to the coding agent.
