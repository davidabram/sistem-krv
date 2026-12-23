use std::io::{Read, Write};
use std::sync::{Arc, OnceLock};

use rustls::pki_types::ServerName;
use rustls::{ClientConfig, ClientConnection};
use rustls_platform_verifier::Verifier;

use crate::error;

static CONFIG: OnceLock<Arc<ClientConfig>> = OnceLock::new();

pub struct Connection {
    tls: ClientConnection,
    plain: Vec<u8>,
    closed: bool,
}

fn prepare() -> Result<(), String> {
    let provider = Arc::new(rustls::crypto::aws_lc_rs::default_provider());
    let verifier = Verifier::new(provider.clone()).map_err(|error| error.to_string())?;
    let mut config = ClientConfig::builder_with_provider(provider)
        .with_safe_default_protocol_versions()
        .map_err(|error| error.to_string())?
        .dangerous()
        .with_custom_certificate_verifier(Arc::new(verifier))
        .with_no_client_auth();
    config.alpn_protocols = vec![b"http/1.1".to_vec()];
    let _ = CONFIG.set(Arc::new(config));
    Ok(())
}

fn open(name: &str) -> Result<Connection, String> {
    let config = CONFIG.get().ok_or("TLS is not prepared")?;
    let name = ServerName::try_from(name.to_owned()).map_err(|error| error.to_string())?;
    let mut tls =
        ClientConnection::new(config.clone(), name).map_err(|error| error.to_string())?;
    tls.set_buffer_limit(None);
    Ok(Connection {
        tls,
        plain: Vec::new(),
        closed: false,
    })
}

impl Connection {
    fn feed(&mut self, mut data: &[u8]) -> Result<(), String> {
        while !data.is_empty() {
            self.tls
                .read_tls(&mut data)
                .map_err(|error| error.to_string())?;
            let state = self
                .tls
                .process_new_packets()
                .map_err(|error| error.to_string())?;
            let start = self.plain.len();
            self.plain.resize(start + state.plaintext_bytes_to_read(), 0);
            self.tls
                .reader()
                .read_exact(&mut self.plain[start..])
                .map_err(|error| error.to_string())?;
            self.closed |= state.peer_has_closed();
            if self.closed {
                break;
            }
        }
        Ok(())
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn sistem_tls_prepare() -> i32 {
    error::status(prepare)
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sistem_tls_open(name: *const u8, len: usize) -> *mut Connection {
    error::guard(|| open(unsafe { error::text(name, len) }?))
        .map_or(std::ptr::null_mut(), |connection| {
            Box::into_raw(Box::new(connection))
        })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sistem_tls_close(connection: *mut Connection) {
    if !connection.is_null() {
        drop(unsafe { Box::from_raw(connection) });
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sistem_tls_handshaking(connection: *const Connection) -> i32 {
    i32::from(unsafe { &*connection }.tls.is_handshaking())
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sistem_tls_closed(connection: *const Connection) -> i32 {
    i32::from(unsafe { &*connection }.closed)
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sistem_tls_feed(
    connection: *mut Connection,
    data: *const u8,
    len: usize,
) -> i32 {
    error::status(|| unsafe { &mut *connection }.feed(unsafe { error::bytes(data, len) }))
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sistem_tls_take(
    connection: *mut Connection,
    out: *mut u8,
    cap: usize,
) -> usize {
    let mut out = unsafe { std::slice::from_raw_parts_mut(out, cap) };
    error::guard(|| {
        unsafe { &mut *connection }
            .tls
            .write_tls(&mut out)
            .map_err(|error| error.to_string())
    })
    .unwrap_or(0)
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sistem_tls_write(
    connection: *mut Connection,
    data: *const u8,
    len: usize,
) -> i32 {
    error::status(|| {
        unsafe { &mut *connection }
            .tls
            .writer()
            .write_all(unsafe { error::bytes(data, len) })
            .map_err(|error| error.to_string())
    })
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn sistem_tls_read(
    connection: *mut Connection,
    out: *mut u8,
    cap: usize,
) -> usize {
    let plain = unsafe { &mut (*connection).plain };
    let len = plain.len().min(cap);
    unsafe { error::copy_out(&plain[..len], out, cap) };
    plain.drain(..len);
    len
}
