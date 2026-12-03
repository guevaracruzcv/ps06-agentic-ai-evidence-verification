# PS06 Follow-up: When Does an Agent Add Value to Evidence Verification?

This pilot extends the [original PS06 submission](https://github.com/guevaracruzcv/ps06-agentic-ai-evidence-verification/commit/3a15104ea129438edfc3c2346044c6a94f033aa9). It asks whether a local AI agent improves decisions about accepting or rechecking evidence for public administration in Cabo Verde.

## Demo video

[Watch the four-minute PS06 follow-up demo](https://1drv.ms/v/c/a6a91cb71160b1a9/IQBCdG4qMnthTYk4ze_AzmKZAUhtGikvDtjGvQvFAIB8cOU?e=wTA2aO). It shows what changed in the code, how Python flagged the calibration mismatch, and how the agent compared with Python rules on the three test cases.

## Method

The v2 comparison gave deterministic Python rules and a local Qwen3:4b agent the same requests, prepared excerpts and arithmetic checks. Both used the same Python code to apply their decisions. A fixed rubric scored the action, source and result before human correction. The known calibration case was excluded from the three-case comparison.

## Results

| Case | Both methods selected | Result | Rules (s) | Agent (s) |
| --- | --- | --- | ---: | ---: |
| A: consistent synthetic headcount | ACCEPT / A-A | Answered; no review needed | 0.000 | 8.781 |
| B: inconsistent synthetic headcount | REINSPECT / B-A | Preserved the reported 735 and calculated 736; flagged for review | 0.000 | 6.235 |
| C: annual vs. semester unemployment | ACCEPT / C-BCV | Annual 2025 rate: 6.2%, down 1.8 percentage points from 2024. The 4.9% figure refers to the second semester. | 0.001 | 15.811 |

Both methods passed all three cases. A repeat run on the same inputs produced the same scores, actions and sources. On the first run, the agent took about 31 seconds in total; Python took about 1 millisecond at the displayed precision. Human review time was not measured.

## What calibration revealed

The report listed 8,959 Education and Sports staff, while its two counts summed to 8,960. In v1, the agent chose ACCEPT without a valid source ID, triggering a technical fallback to human review. In v2, it chose a valid source ID and noticed the discrepancy but still chose ACCEPT, assuming without evidence that a difference of one was tolerable. The shared Python check correctly flagged the result for review. The agent's decision still failed the rubric.

## Implication for public administration

The agent did not improve decision accuracy on these three prepared cases. Keep arithmetic and review safeguards in Python. A useful next test would ask whether an agent can locate and cite a reporting period that is not already labelled, then compare accuracy and total time including human review. This pilot did not test live PDF reading, generalisation to new cases, or cost savings against a paid API.

## Reproduce the comparison

The recorded run used Windows, Git Bash, Python 3.14.7, Ollama 0.40.19 and Qwen3:4b (model ID prefix 359d7dd4bcda). With Ollama running and the model installed, run the following from this directory. Use fresh output directories.

    python evaluate.py --method both --phase calibration --output rerun-calibration-v1
    python evaluate_v2.py --method both --phase calibration --output rerun-calibration-v2
    python evaluate_v2.py --method both --phase candidate --output rerun-comparison-v2

To run the Python baseline only, replace --method both with --method rules. If Ollama or the model is unavailable, check that the log contains agent rows before treating the run as a comparison.

Recorded logs: [v1 calibration](results/results-calibration/results.json), [v2 calibration](results/results-calibration-v2/results.json), [v2 comparison](results/results-paired-v2/results.json), and [repeat run](results/results-paired-reproduction/results.json).
