//! The API as a Cloudflare Worker, built by worker-build. It serves the same
//! routes as the CLI, at the paths in routes.json.

use worker::{Context, Env, Request, Response, Result, event};

#[event(fetch)]
async fn fetch(req: Request, _env: Env, _ctx: Context) -> Result<Response> {
    match crate::handle(req.method().as_ref(), &req.path()) {
        Some(body) => Response::from_json(&body),
        None => Response::error("not found", 404),
    }
}
