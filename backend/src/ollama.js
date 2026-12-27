// The one place that talks to Ollama on the Mac.
export const ollamaHost = () => process.env.OLLAMA_HOST || 'http://localhost:11434';

/** One chat turn. Returns { text, logprobs }. `images` are base64 strings. */
export async function chat({ model, system, prompt, images, format, logprobs = false, maxTokens = 512, timeoutMs = 120000 }) {
  // Models that reason first (Qwen 3, Gemma 4) would spend the token limit thinking and answer
  // nothing. OLLAMA_THINK=false turns that off; unset leaves each model's own default.
  const think = process.env.OLLAMA_THINK === undefined ? undefined : process.env.OLLAMA_THINK !== 'false';
  const messages = system ? [{ role: 'system', content: system }] : [];
  messages.push({ role: 'user', content: prompt, ...(images && { images }) });
  const response = await fetch(`${ollamaHost()}/api/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    signal: AbortSignal.timeout(timeoutMs),
    body: JSON.stringify({
      model, messages, stream: false,
      ...(think !== undefined && { think }),
      ...(format && { format }),
      ...(logprobs && { logprobs: true, top_logprobs: 10 }),
      options: { temperature: 0, seed: 1, num_ctx: 4096, num_predict: maxTokens },
    }),
  });
  if (!response.ok) {
    const detail = await response.json().catch(() => ({}));
    throw new Error(`Ollama: ${detail.error || response.statusText}`);
  }
  const data = await response.json();
  return { text: data.message.content, logprobs: data.logprobs };
}
