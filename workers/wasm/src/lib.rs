//! Stand-in for an app's setup work: count the primes below `limit`.
#[no_mangle]
pub extern "C" fn setup(limit: u32) -> u32 {
    let n = limit as usize;
    let mut composite = vec![false; n];
    let mut count = 0;
    for i in 2..n {
        if !composite[i] {
            count += 1;
            for j in (i.saturating_mul(i)..n).step_by(i) {
                composite[j] = true;
            }
        }
    }
    count
}
