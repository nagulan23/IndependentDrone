// The one place that talks to Ollama on the Mac.
export const ollamaHost = () => process.env.OLLAMA_HOST || 'http://localhost:11434';

/** One chat turn. Returns { text, logprobs }. `images` are base64 strings. */
export async function chat({ model, system, prompt, images, format, logprobs = false, maxTokens = 512, timeoutMs = 120000 }) {
  const messages = system ? [{ role: 'system', content: system }] : [];
  messages.push({ role: 'user', content: prompt, ...(images && { images }) });
  const response = await fetch(`${ollamaHost()}/api/chat`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    signal: AbortSignal.timeout(timeoutMs),
    body: JSON.stringify({
      model, messages, stream: false,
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
