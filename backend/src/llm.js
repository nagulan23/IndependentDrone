const OLLAMA_HOST = process.env.OLLAMA_HOST || 'http://localhost:11434';
const MODEL = process.env.OLLAMA_MODEL || 'qwen2.5-coder:7b';

/**
 * System prompt instructing the LLM to output structured Function Calls
 */
const SYSTEM_PROMPT = `
You are an AI Drone Dispatch Orchestrator. Your job is to translate human natural language flight requests into structured JSON tool calls.

Available Tools:
1. takeoff(altitude: number) -> Use when user asks to take off or climb to a specific height (default altitude = 5).
2. land() -> Use when user asks to land the vehicle.
3. flyTo(latitude: number, longitude: number, altitude: number) -> Use when specific GPS coordinates are provided.
4. measureTarget(target_object: string) -> Use when asked to measure or inspect a tree, building, or object.
5. returnToLaunch() -> Use when asked to return home or return to launch.

OUTPUT FORMAT:
Return ONLY a valid JSON object matching this schema without any markdown formatting or commentary:
{
  "actions": [
    { "tool": "takeoff", "args": { "altitude": 5 } },
    { "tool": "measureTarget", "args": { "target_object": "tree" } }
  ]
}
`;

export async function parseNaturalLanguageCommand(userPrompt) {
  try {
    console.log(`[LLM Orchestrator] Processing prompt: "${userPrompt}"`);

    const response = await fetch(`${OLLAMA_HOST}/api/generate`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        model: MODEL,
        system: SYSTEM_PROMPT,
        prompt: userPrompt,
        stream: false,
        format: 'json',
      }),
    });

    if (!response.ok) {
      throw new Error(`Ollama HTTP Error: ${response.statusText}`);
    }

    const data = await response.json();
    const parsed = JSON.parse(data.response);
    console.log('[LLM Orchestrator] Parsed Actions:', JSON.stringify(parsed, null, 2));

    return parsed.actions || [];
  } catch (error) {
    console.warn('[LLM Fallback] Ollama not reachable or invalid JSON, falling back to rule-based parser:', error.message);
    
    // Rule-based fallback if Ollama is not currently running locally
    const lower = userPrompt.toLowerCase();
    const actions = [];

    if (lower.includes('take off') || lower.includes('takeoff') || lower.includes('fly up')) {
      const match = lower.match(/\b(\d+)\s*(m|meter|meters|feet)?\b/);
      const alt = match ? parseFloat(match[1]) : 5.0;
      actions.push({ tool: 'takeoff', args: { altitude: alt } });
    }

    if (lower.includes('return to launch') || lower.includes('return home') || /\brtl\b/.test(lower)) {
      actions.push({ tool: 'returnToLaunch', args: {} });
    } else if (/\bland\b|come down/.test(lower)) {
      actions.push({ tool: 'land', args: {} });
    }

    const fly = lower.match(/(?:fly|go|navigate) to[^\d-]*(-?\d+\.\d+)[^\d-]+(-?\d+\.\d+)(?:[^\d-]+(\d+(?:\.\d+)?))?/);
    if (fly) {
      actions.push({ tool: 'flyTo', args: { latitude: parseFloat(fly[1]), longitude: parseFloat(fly[2]), altitude: fly[3] ? parseFloat(fly[3]) : 5.0 } });
    }

    if (lower.includes('measure') || lower.includes('tree') || lower.includes('height')) {
      actions.push({ tool: 'measureTarget', args: { target_object: 'tree' } });
    }

    return actions;
  }
}
