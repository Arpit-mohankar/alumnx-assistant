const OFFLINE = "Can't reach the server. Please check your connection and try again.";

async function request(path, options) {
  let response;
  try {
    response = await fetch(`/api${path}`, options);
  } catch {
    throw new Error(OFFLINE);
  }
  if (response.ok) return response;
  const body = await response.json().catch(() => null);
  const error = new Error(typeof body?.detail === "string" ? body.detail : "Something went wrong. Please try again.");
  error.status = response.status;
  throw error;
}

export async function getJson(path) {
  return (await request(path)).json();
}

export async function send(method, path, body) {
  const options = { method };
  if (body) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  await request(path, options);
}

/** Post a message or resume and call onEvent(kind, data) as the server reports progress. */
export async function stream(path, body, onEvent) {
  const isForm = body instanceof FormData;
  const response = await request(path, {
    method: "POST",
    headers: isForm ? undefined : { "Content-Type": "application/json" },
    body: isForm ? body : JSON.stringify(body),
  });
  const reader = response.body.pipeThrough(new TextDecoderStream()).getReader();
  let buffer = "";
  let finished = false;
  try {
    for (;;) {
      const { value, done } = await reader.read();
      if (done) break;
      buffer += value;
      const blocks = buffer.split("\n\n");
      buffer = blocks.pop();
      for (const block of blocks) {
        const [kind, data] = block.split("\n");
        const name = kind.slice("event: ".length);
        if (name === "reply" || name === "error") finished = true;
        onEvent(name, JSON.parse(data.slice("data: ".length)));
      }
    }
  } catch {
    if (!finished) throw new Error(OFFLINE);
  }
  if (!finished) throw new Error("The reply was cut off. Please try again.");
}
