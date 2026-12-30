# How ZELL works

For anyone who wants to check a result, build on it or argue with it. The engine is in
[`backend/app/simulation`](../backend/app/simulation), and the statistics are one file,
[`study.py`](../backend/app/simulation/study.py).

## A run

A run copies the current population, so later edits can't change a finished study. Time moves in cycles, and a
cycle is a day, week, month or year. In each one ZELL:

1. writes the news about the cycle before, from its counts and up to eight people's actions
2. works out what reaches each person
3. asks the model one question per person
4. saves everyone's state, so the run can be continued or branched from there.

The answer has a fixed shape: thoughts, one of 18 emotions, life compared with normal (from −2, much worse, to 2, much
better), an action, a plan, whether they have decided to move away and where to, whether they came to trust someone more
or less, and a sentence said to a friend. For trust, they first say whom they think of and what that person or
institution did. Asked for a verdict first, small models often contradict their own reason. An answer that doesn't fit
is asked for once more, then left out. If fewer than half the people give a usable answer, the run stops and says so.

## What a person knows

Only what is in their prompt: who they are, what reached them, and what they remember.

- **Who they are.** Name, age, home and occupation ([where those come from](../backend/app/data/SOURCES.md)). A character
  and four circumstances (risk, trust in institutions, savings, roots) are drawn at random and never guessed from country
  or occupation. They keep a population from collapsing into one average person, and give you known groups to compare.
  A written persona is optional.
- **What reached them.** New events, the last three they already knew of, the news, and what up to two people they know
  said.
- **What they remember.** The last two cycles and the three strongest memories before those. A memory is stronger the
  more it changed: mood, a decision to move, trust. It loses a fifth of its strength each cycle.

## How news travels

An event is announced to everyone, or to some countries, some occupations or a random share of people. The rest can
still hear of it:

- **From someone they know.** Each person knows about four others, mostly nearby or in similar work, with about one tie
  in six leading somewhere random. In each cycle they hear what up to two of them said the cycle before.
- **From the news**, a cycle later. World news reaches everyone. The three largest countries in the run get their own as
  well, if at least five people live there.

Someone told by a friend knows what the friend said, not the original announcement. That is why a message can change on
the way. Timelines shows the longest chain, sentence by sentence.

## Branches and controls

A branch starts from the saved state at the end of a cycle, so both timelines share the same people with the same
memories.

| Timeline | What it is |
| --- | --- |
| **Changed** | Continues with a different event, audience, condition or model |
| **Control** | Continues without the change. If the original run went far enough, that is the control |
| **Unchanged rerun** | The control again with another seed. Only luck is different |

For the same person in the same cycle, the changed branch and its control send the model the same seed. Their answers
should only differ where their input did. Not every model server can promise that, so ZELL measures it: of the people who
received identical input in the first cycle after the branch, how many repeated their action?

## Judging a difference

Each person is compared with themselves: their value with the change, minus their value without it. The comparison
covers the last cycle, or each person's average over every cycle since the branch.

| Measure | Value for one person |
| --- | --- |
| Leaving home | 1 if they have decided to move away, otherwise 0 |
| Lost trust, gained trust | 1 if they said so this cycle, otherwise 0 |
| Mood | −2 to 2, compared with an ordinary cycle |

The effect is the mean of those differences. Its 95% interval is

$$\bar d \pm t \cdot w \cdot \frac{s}{\sqrt n}$$

where $s$ is their standard deviation, $n$ the number of people, $t$ comes from Student's t distribution and $w$ widens
the interval for whole runs drifting apart. To find $w$, ZELL compares every two unchanged runs with different seeds, on
leaving and on trust, in every cycle since the branch (or on the averages, when you compare those):

$$w^2 = \max\left(1,\ \frac{\sum \bar d^2}{\sum s^2 / n}\right)$$

If unchanged runs differ no more than individual luck explains, $w$ is 1. If they differ by more, the interval grows and
its degrees of freedom drop from $n-1$ to twice the number of reruns.

| ZELL says | When |
| --- | --- |
| Clear difference | The interval leaves out zero, and the difference is larger than any between unchanged runs |
| Could be chance | One of those isn't true |
| Not checked against chance | The interval leaves out zero, but there is no unchanged rerun to compare with |
| No difference | Everyone had the same value in both timelines |
| Too few agents | Fewer than five people answered in both |

In simulated data with 8 to 300 people and no real effect, this rule called 1 to 6% of single cycles clear, and up to 9%
of averages over cycles in large groups with one rerun. Four measures are tested at once, so one of them can look clear by
luck.

When a change is run more than once, each run is paired with the control that has its seed, and the differences are
averaged per person before any of this.

### Several options

Branch a run in more than one way and Timelines puts the options side by side, each against its own control. Whether two
intervals overlap doesn't settle which option is better. So you can also measure them against one of the options, with
the same people paired in the same way.

To find out how many people have to hear something, **Vary how many hear it** makes three options of one event: told to 10%,
to 30% and to everyone.

Every option adds four more tests, and with them another chance that luck looks like a result. The page counts them for
you. A good option is worth repeating before you rely on it.

### The same change with other people

A result can hang on who happened to take part. **Repeat with other people** draws a new group with the same mix of
countries, ages and occupations, in any size, and runs the study and the branch again. The events, conditions and model
stay the same.

Each group gets its own verdict. Then everyone is judged as one large group, which is possible because nobody takes part
twice. The effect is the mean over all people, and $w$ comes from the unchanged runs of every group. Those drift
independently, so part of their drift $D_g$ cancels out, and the size $n_g$ of each group decides how much it counts:

$$D = \frac{\sqrt{\sum (n_g D_g)^2}}{\sum n_g}$$

In simulated data with no real effect, the joint verdict was clear in 1 to 6% of cases. It also misses less: where a group
of 100 found a real effect 45% of the time, adding the first 24 people made it 57%.

## Asking questions

Nothing you ask changes a run.

- **Ask the records.** ZELL writes the answer itself from every recorded answer: the counts, and on a branch the
  verdict, who decided something in only one timeline, and the six people the change moved most beside themselves.
  A model never writes a conclusion or sees a count, because small ones turn results around. It gets what people said,
  first the answers closest to the question by word overlap (TF-IDF), and points at up to three passages. ZELL looks up
  whose words those are and only underlines what was really said. Without a model, you get the closest answers.
- **Interview.** A person answers as they were at a saved cycle, in either timeline.
- **Poll.** The same people are asked in both timelines. Everyone sees the answers in their own random order, because
  models favour the first ones they see. Shares have 95% Wilson intervals.

## Checks on a run

The Dashboard looks for the usual ways simulated people go wrong, and says what to try.

| Check | Passes when |
| --- | --- |
| Usable answers | At least 90% of the planned answers were usable |
| Agents acting alike | At most 30% did nearly the same as someone else in the last cycle |
| One shared feeling | At most 70% felt the same in the last cycle |
| Agents repeating themselves | At most 25% of actions repeat the same person's previous one |

Two actions count as nearly the same when they share 60% of their words.

## What a result can't tell you

A study shows how one language model plays these people. It is not a survey or a forecast. Use it to find questions,
explanations and weak spots in a plan, then test those with real people.

Research on simulations like this one keeps finding the same problems, and ZELL is built around them:

- **People come out too alike.** Models tend to play [an “average persona”](https://arxiv.org/abs/2506.19806), which hides
  [differences between groups](https://arxiv.org/abs/2604.06663). Hence the random circumstances and the sameness check.
- **The same prompt doesn't always get the same answer**, [even at temperature 0](https://arxiv.org/abs/2601.19934), and
  in groups [small differences grow](https://arxiv.org/abs/2603.09127). Hence the unchanged reruns.
- **One run proves little.** Most studies rely on [single runs or subjective
  judgement](https://arxiv.org/abs/2508.21740). Hence the controls, intervals and verdicts.

## Files

| Format | For |
| --- | --- |
| PDF, LaTeX, HTML, Markdown | The report, with figures, tables and the checks |
| CSV, JSON Lines | One row per person and cycle. A branch comes with its controls, an original with everything branched from it |
| `.zell` | The whole study: every run, branch, saved state, interview and poll |

Compile the LaTeX with XeLaTeX, LuaLaTeX or Tectonic. Its figures are drawn with pgfplots, so you can restyle them.

### Columns

| Column | Meaning |
| --- | --- |
| `timeline`, `study_arm` | The run's name, and whether it is the `original`, `changed` or `unchanged` |
| `seed`, `run_id` | Which timeline. A changed run and its control share a seed |
| `cycle`, `after_branch` | When, and 1 once the timelines have split |
| `agent_id`, `name`, `age`, `country`, `region`, `role`, `character` | Who |
| `trait_risk`, `trait_institutions`, `trait_savings`, `trait_roots` | Circumstances drawn at random |
| `emotion`, `mood` | One word, and −2 to 2 |
| `leaving`, `destination` | 1 if they have decided to move away, and where to |
| `trust`, `trust_target` | `increase`, `decrease` or `none`, and in whom |
| `action`, `thoughts`, `plan`, `said` | Their own words |

In the CSV, text that starts like a formula gets a leading `'`, so that a spreadsheet doesn't run it. JSON Lines has the
text as it was written.

### Working with the rows

For the export of a branch, this gives the same effect on leaving home that ZELL shows:

```python
import pandas as pd

rows = pd.read_csv("study.csv")
last = rows[rows.cycle == rows.cycle.max()]
changed = last[last.study_arm == "changed"]
control = last[(last.study_arm == "unchanged") & last.seed.isin(changed.seed)]
pairs = changed.merge(control, on=["seed", "agent_id"], suffixes=("_with", "_without"))
gap = pairs.leaving_with - pairs.leaving_without
print(f"{gap.mean():+.3f}, standard error {gap.sem():.3f}, {len(gap)} people")
```

To get the joint effect of a study and its repeats, export the branch from each and stack the files with `pd.concat` first.
In the export of an original, handle one `timeline` at a time.

A `.zell` file is compressed JSON:

```python
import gzip, json

study = json.load(gzip.open("study.zell"))
print([run["label"] for run in study["runs"]], list(study["tables"]))
```
