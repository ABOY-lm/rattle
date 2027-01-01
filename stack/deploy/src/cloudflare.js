// The Worker in front of the app and the Durable Object that holds one container of it. PORT, HEALTH,
// INSTANCES and SIZE stand above.

// A container without a request for this long is stopped. The most that Cloudflare takes is 6 hours.
const IDLE_MS = 10 * 60 * 1000;
// A container that isn't healthy after this long is stopped, and the request is answered with 503.
const START_MS = 30 * 1000;

export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    // `wrangler dev` serves plain HTTP on this machine.
    const local = url.hostname === "localhost" || url.hostname === "127.0.0.1";
    if (url.protocol === "http:" && !local) {
      url.protocol = "https:";
      return Response.redirect(url.href, 308);
    }
    const instance = Math.floor(Math.random() * INSTANCES);
    return env.APP.getByName(`app-${instance}`).fetch(request);
  },
};

export class App {
  constructor(state, env) {
    this.container = state.container;
    // The variables and secrets of the Worker are those of the app. A binding is an object and stays here.
    this.variables = Object.fromEntries(Object.entries(env).filter(([, value]) => typeof value === "string"));
    // The one start that every request waits for, and whether it has ended well.
    this.starting = undefined;
    this.started = false;
  }

  async fetch(request) {
    try {
      await this.ready();
    } catch {
      return new Response("The app is not ready.\n", { status: 503, headers: { "Retry-After": "5" } });
    }
    const url = new URL(request.url);
    const headers = new Headers(request.headers);
    // Written here, so an app may believe them: a client can send either of its own.
    headers.set("X-Forwarded-Proto", url.protocol.slice(0, -1));
    const client = headers.get("CF-Connecting-IP");
    if (client === null) {
      headers.delete("X-Forwarded-For");
    } else {
      headers.set("X-Forwarded-For", client);
    }
    // TLS ended in front of this Worker. The host stays the one that the client asked for.
    url.protocol = "http:";
    try {
      return await this.app().fetch(new Request(url, new Request(request, { headers, redirect: "manual" })));
    } catch {
      // Never sent again: the app may have acted on it. The next request asks for the health first.
      this.forget();
      return new Response("The app did not answer.\n", { status: 502 });
    }
  }

  app() {
    return this.container.getTcpPort(PORT);
  }

  forget() {
    this.starting = undefined;
    this.started = false;
  }

  ready() {
    if (this.started && !this.container.running) {
      this.forget();
    }
    this.starting ??= this.start().then(
      () => {
        this.started = true;
      },
      (error) => {
        this.forget();
        throw error;
      },
    );
    return this.starting;
  }

  async start() {
    if (!this.container.running) {
      this.container.start({
        image: this.container.images.app,
        instance: SIZE,
        env: { ...this.variables, PORT: String(PORT) },
        enableInternet: true,
      });
    }
    await this.container.setInactivityTimeout(IDLE_MS);
    const end = Date.now() + START_MS;
    while (Date.now() < end) {
      if (await this.healthy()) {
        return;
      }
      if (!this.container.running) {
        throw new Error("the container ended");
      }
      await new Promise((resolve) => setTimeout(resolve, 200));
    }
    await this.container.destroy();
    throw new Error("the app was not healthy in time");
  }

  async healthy() {
    try {
      const signal = AbortSignal.timeout(2000);
      const answer = await this.app().fetch(`http://app${HEALTH}`, { signal, redirect: "manual" });
      await answer.body?.cancel();
      return answer.status === 200;
    } catch {
      return false;
    }
  }
}
