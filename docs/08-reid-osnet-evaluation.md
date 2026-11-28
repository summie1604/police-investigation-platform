# Re-ID backend options: should OSNet replace the current ResNet50?

**Decision: do not replace yet.** Add OSNet as an optional backend behind the existing `AppearanceEmbedder`
interface. A/B it against ResNet50 on department-labelled cross-camera identities with the evaluation
framework (`07-ai-evaluation-framework.md`). Switch the default only if it wins on the dev split and then
confirms on the sealed test split.

## 1. What we run today

`ai_engine/appearance.py` uses torchvision ResNet50 with **ImageNet classification weights**, `fc` removed,
a 2048-d embedding and 128×64 input. This is ported from NewVis `NeuralReIDEmbedder`.
- It has never been trained to tell people apart. Its features encode object category, colour and texture.
- Observed on our two-camera footage: the same cyclist ranked first at 0.71, but many different people
  also scored 0.5–0.7. That is weak separation.
- Its rank-1 and mAP on any Re-ID dataset or on department footage have **not been measured**.

## 2. Options compared

| Option | What it is | Expected identity discrimination | Compute (per crop) | Licence / data provenance | Offline install | Risk |
|---|---|---|---|---|---|---|
| A. ResNet50 ImageNet (current) | generic classifier features | weak | ~4 GFLOPs, 2048-d | BSD (torchvision); ImageNet terms | yes (weights cached) | Low engineering risk, low accuracy |
| B. OSNet x1_0 **ImageNet-only** | Re-ID architecture, classification weights | not established; architecture alone does not make it a Re-ID model | ~0.98 GFLOPs, 512-d | torchreid MIT; ImageNet | needs weights file | NewVis defaulted to this; likely little better than A |
| C. OSNet x1_0 **Re-ID-trained** (MSMT17 / Market-1501) | purpose-trained person Re-ID | strong in-domain. Published (Zhou et al., ICCV 2019): Market-1501 rank-1 94.8%, mAP 84.9%. Cross-domain (new cameras) is markedly lower and must be measured | ~0.98 GFLOPs, 512-d (lighter than A) | Model code MIT, but **training datasets are research / non-commercial licensed**, and DukeMTMC was withdrawn for ethical reasons. Needs legal review for police use | needs weights file | Best expected accuracy. Licence and dataset-provenance risk |
| D. OSNet-AIN / IBN variants (domain-generalisation) | trained to transfer across camera domains | better than C on unseen cameras per the authors' follow-up work; must be measured | similar to C | same as C | needs weights | Same licence question as C |
| E. ResNet50 BoT / FastReID (Re-ID-trained) | strong baseline, Re-ID trained | strong in-domain | ~4 GFLOPs | Apache-2.0 code; same dataset licence issue | needs weights | Heavier than OSNet for similar accuracy |
| F. Fine-tune on department data | adapt C/D to own cameras | potentially best | training needs GPU | own data. Needs legal basis for retaining identity labels | — | Governance-heavy; only after measuring C/D |

None of these is facial recognition. All of them remain *candidate ranking* aids, and investigator
confirmation is still required.

## 3. Expected answer

OSNet would improve matching **only if Re-ID-trained weights (C or D) are used**. Swapping to OSNet with
ImageNet weights (B), which is what the reference project defaulted to, is not expected to help much.
The main uncertainty is domain shift to our camera angles, resolutions and night/IR footage. That is
exactly what the evaluation measures.

## 4. A/B protocol (no replacement until it passes)

1. **Code.** Add `backend="osnet"` to `AppearanceEmbedder`.
   - Use `torchreid.utils.FeatureExtractor`, or an ONNX export loaded with onnxruntime to avoid the torchreid dependency.
   - Use 256×128 RGB input with ImageNet normalisation, as NewVis's ONNX path already does.
   - Store the backend name with every embedding. This already happens: `appearance_embeddings.backend`.
     Similarity search only compares like-for-like backends, so both backends can coexist during the trial.
2. **Weights.** Obtain the weights only after:
   - legal review of the training-data licence;
   - recording the weights' SHA-256 in the frozen config.
3. **Dev split.** Run `evaluation.run_eval` once with `--appearance resnet50` and once with `--appearance osnet`.
   Compare rank-1, rank-5, mAP and the precision/recall at the candidate threshold.
4. **Decide on dev.** Adopt only if all of these hold:
   - rank-5 improves by ≥ 10 points;
   - the 95% CIs do not overlap;
   - precision at the operating threshold is not worse.
5. **Confirm on test.** Freeze the config and run the test split once. Report the result in the accuracy register.
6. **Migrate.** Re-embed existing recordings in a background job (the original evidence is untouched).
   - Keep the old embeddings until the migration is verified.
   - Note the backend in reports. Similarity scores are not comparable across backends.

## 5. Cost of adopting C/D

- **CPU:** about a quarter of ResNet50's FLOPs, so embedding becomes cheaper.
- **Embedding storage:** 512-d instead of 2048-d (4× smaller).
- **Code:** one new backend branch (≈60 lines), the ONNX export script, and tests.
- **Governance:** the licence review is the long pole, not the engineering.
