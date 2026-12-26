# Phase 5: ground vision and LLM

Written 2026-12-26. This is roadmap items 4 and 5 of `PLAN_general_purpose_drone.md` (section 5), agreed with Nagulan the same day. Results go in `progress.md`, interfaces in `CONTRACT.md`.

## Goal
"Find the white van" works end to end: a language model on the Mac plans the search, the drone sweeps and returns candidates, and a vision model on the Mac looks at each candidate's picture and puts the van first.

## Decisions
| Topic | Decision | Why |
| :-- | :-- | :-- |
| Ollama | Reuse the existing install on the Mac | It is current, and `qwen2.5-coder:7b` in it is what the backend already uses. Nothing in it is unused |
| Vision model | `qwen2.5vl:7b` through that Ollama (6 GB on disk) | Free per call, keeps pictures on the Mac |
| Planner | `qwen2.5-coder:7b`, then the rule-based parser. The plan was to use one model for both jobs if it planned as well | It did not: 14 of 18 plans right against 18 of 18, and it searched 15 m south instead of north |
| Ranking | By the likelihood of yes, not by the plain answer | The model is cautious about simple shapes, but wrong descriptions score near zero |
| Confidence | From the probability the model gives to the word "yes" against "no" | A number the model writes about itself means little |
| What the drone detects | A new `any` detector: whatever stands out from the ground's colour | White is not in the colour table, and a colour filter for the target would hide the wrong answers from the vision model |
| What the model sees | A clean crop around the candidate, with no box drawn on it | Several things can be in one frame; the question is about one of them |
| Test objects | Built from boxes, cylinders and ellipsoids by a script | No downloads or licences, and the simulated lidar (so the obstacle guard) sees only those shapes |
| Who decides | The model ranks; a person still confirms before the drone goes to a candidate | Agreed in the general plan |

## Steps and their checks
1. **Vision service.** `backend/src/vision.js`, `POST /api/vision/ask`. Check: `scripts/phase5_vision_check.sh`, saved photos in `backend/test_photos/` with known answers.
2. **Planning test.** `backend/src/eval_planner.js`: sentences with expected tool calls, scored per model. The model that wins becomes the default in `backend/src/llm.js`.
3. **Test objects.** `simulation/phase5_objects.sh`: a white van, a person, a house with an open and a closed door.
4. **Ranked search.** `searchArea` takes a `target` in words. Check: `scripts/phase5_search_check.sh`, one typed command, real models, the van ranked above a red car.
5. Earlier checks still pass; docs updated; pull request.

## Not in this phase
The building-entrance task with its close side-on pass, and any detector running on the drone.
