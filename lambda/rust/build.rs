fn main() {
    println!("cargo:rerun-if-env-changed=BLOOD_AWSLC_DIR");
    if std::env::var_os("CARGO_FEATURE_BLOOD_AWSLC").is_some() {
        let dir = std::env::var("BLOOD_AWSLC_DIR").expect("BLOOD_AWSLC_DIR is not set");
        println!("cargo:rustc-link-search=native={dir}");
        println!("cargo:rustc-link-lib=static=anomaly_awslc_crypto");
        println!("cargo:rustc-link-lib=dl");
        println!("cargo:rustc-link-lib=pthread");
    }
}
