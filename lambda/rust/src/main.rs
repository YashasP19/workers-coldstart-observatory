use serde::Serialize;
use std::time::Instant;

#[cfg(feature = "aws-lc-sys")]
use aws_lc_sys::RAND_bytes;

#[cfg(feature = "blood-awslc")]
extern "C" {
    #[link_name = "anomaly_awslc_RAND_bytes"]
    fn RAND_bytes(out: *mut u8, len: usize) -> std::ffi::c_int;
}

#[derive(Serialize)]
struct Report {
    cold: bool,
    first_awslc_ns: u64,
    second_awslc_ns: u64,
    app_init_ns: u64,
}

fn timed_random() -> u64 {
    let mut buf = [0u8; 32];
    let start = Instant::now();
    // SAFETY: the pointer and length describe `buf`.
    let status = unsafe { RAND_bytes(buf.as_mut_ptr(), buf.len()) };
    let elapsed = start.elapsed().as_nanos() as u64;
    assert_eq!(status, 1);
    elapsed
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let started = Instant::now();
    // The "next" call blocks until an invocation arrives, so no timeouts.
    let agent = ureq::agent();
    let first = timed_random();
    let second = timed_random();

    let api = std::env::var("AWS_LAMBDA_RUNTIME_API").unwrap_or_else(|_| "127.0.0.1:9001".into());
    let base = format!("http://{api}/2018-06-01/runtime/invocation");
    let app_init = started.elapsed().as_nanos() as u64;
    let mut cold = true;

    loop {
        let event = agent.get(&format!("{base}/next")).call()?;
        let id = event
            .header("lambda-runtime-aws-request-id")
            .unwrap_or("")
            .to_owned();
        // Drain the body so the connection can be reused.
        event.into_string()?;

        let report = Report {
            cold,
            first_awslc_ns: first,
            second_awslc_ns: second,
            app_init_ns: app_init,
        };
        agent
            .post(&format!("{base}/{id}/response"))
            .set("content-type", "application/json")
            .send_string(&serde_json::to_string(&report)?)?
            .into_string()?;
        cold = false;
    }
}
