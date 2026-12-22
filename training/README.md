# Fine-tuning NOVA's voice into a small model

This folder is the training pathway. It is not a model we trained. Read the next
paragraph before you tell anyone otherwise.

## What this is, in plain words

The plan is a **LoRA fine-tune of an existing open-weights model**: Qwen2.5-1.5B-Instruct,
a model Alibaba released. LoRA means we freeze that model and train a small set of
extra weights (a few tens of megabytes) on top of it, so it copies NOVA's voice. We
did not build the base model, we did not pre-train it, and we never describe the
result as "our model trained from scratch". If it is ever written up, it is "a
fine-tune of Qwen2.5-1.5B-Instruct".

Why a 1.5B model at all, now that the brain is Groq: a tuned small model is for the
cases where the cloud is not there or is not wanted, and for a voice that sounds
like NOVA without a system prompt in front of it. It is not a replacement for the
cloud brain and it never runs on his laptop by default.

## What it costs

Nothing, if it runs on a free Colab notebook, inside the interactive session it is
meant for. Never as a server, never with billing switched on. A T4 on Colab free is
enough for a 1.5B LoRA on a few thousand short exchanges.

## The three steps

1. **Build the data**, on the machine that has the conversations:

   ```
   python training/build_dataset.py --history history.json --persona docs/persona.md --out train.jsonl
   ```

   The history is the same list NOVA already saves under `chat/history`: a JSON list
   of `{"role": "user"|"assistant", "content": "..."}`. Secrets, emails and phone
   numbers are replaced before anything is written; see `REDACTIONS` in the script.
   Read the output before uploading it anywhere. It is a copy of his conversations.

2. **Train**, in Colab, with `nova_lora_colab.ipynb` in this folder. It installs the
   libraries, loads the base model in 4-bit, trains a LoRA on `train.jsonl`, and
   saves the adapter to Google Drive. Nothing is published and no key is used.

3. **Try it before it goes anywhere near the app.** The notebook ends with a cell
   that loads the adapter and answers three questions he actually asks. If the voice
   is wrong, the answer is "the data was wrong", not "the model is bad".

## What this cannot do

- It cannot make a 1.5B model as good as the cloud model at reasoning or code. It
  copies voice and habits; it does not add knowledge.
- It cannot be judged by a loss number. The only test that counts is reading its
  answers.
- It does not ship in the installer. Adapters are a separate download, and only
  after he has heard them.
