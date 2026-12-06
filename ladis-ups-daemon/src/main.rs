#[cfg(not(all(target_os = "linux", target_arch = "x86_64")))]
compile_error!("ladis-ups-daemon requires x86_64 Linux usbfs");

mod pmv;
mod usb;

use std::env;
use std::ffi::{c_char, c_int, c_long};
use std::io::{self, Read, Write};
use std::mem::MaybeUninit;
use std::net::{SocketAddr, TcpListener, TcpStream};
use std::sync::{Arc, Mutex};
use std::thread;
use std::time::{Duration, Instant, SystemTime};
use usb::Ups;

const ENDPOINT: &str = "/ViewPower/workstatus/reqMonitorData";
const POLL_INTERVAL: Duration = Duration::from_secs(2);
const FRESHNESS: Duration = Duration::from_secs(4);

struct Sample {
    body: Arc<str>,
    updated: Instant,
    device: Arc<Ups>,
}

type Latest = Arc<Mutex<Option<Sample>>>;

#[repr(C)]
struct CalendarTime {
    second: c_int,
    minute: c_int,
    hour: c_int,
    date: c_int,
    month: c_int,
    year: c_int,
    weekday: c_int,
    year_day: c_int,
    is_dst: c_int,
    utc_offset: c_long,
    zone: *const c_char,
}

unsafe extern "C" {
    fn localtime_r(seconds: *const c_long, result: *mut CalendarTime) -> *mut CalendarTime;
}

fn current_time() -> io::Result<String> {
    let now = SystemTime::UNIX_EPOCH.elapsed().map_err(io::Error::other)?;
    let seconds = now.as_secs() as c_long;
    let mut result = MaybeUninit::<CalendarTime>::uninit();
    // Linux x86_64 time_t and struct tm on musl and glibc.
    let time = unsafe {
        if localtime_r(&seconds, result.as_mut_ptr()).is_null() {
            return Err(io::Error::other("could not convert sample time"));
        }
        result.assume_init()
    };
    Ok(format!(
        "{{\"date\":{},\"day\":{},\"hours\":{},\"minutes\":{},\"month\":{},\"seconds\":{},\"time\":{},\"timezoneOffset\":{},\"year\":{}}}",
        time.date,
        time.weekday,
        time.hour,
        time.minute,
        time.month,
        time.second,
        now.as_millis(),
        -time.utc_offset / 60,
        time.year,
    ))
}

fn query(device: &Ups, command: &'static [u8]) -> io::Result<Vec<u8>> {
    let response = device.query(command).map_err(|e| {
        io::Error::new(
            e.kind(),
            format!("{}: {e}", String::from_utf8_lossy(command)),
        )
    })?;
    // USBCommEx gives the UPS 100 ms before another command.
    thread::sleep(Duration::from_millis(100));
    Ok(response)
}

fn text_reply(response: &[u8]) -> io::Result<&str> {
    if !response.iter().all(|byte| matches!(byte, b' '..=b'~')) {
        return Err(io::Error::new(
            io::ErrorKind::InvalidData,
            "invalid ASCII PMV reply",
        ));
    }
    Ok(std::str::from_utf8(response).expect("ASCII validated"))
}

enum Protocol {
    Text(f64),
    Simplified,
}

fn poll(latest: Latest, vid: u16, pid: u16) {
    let mut connection = None;
    let mut capacity = pmv::Capacity::default();
    let mut last_error = None;
    loop {
        let started = Instant::now();
        let result: io::Result<Sample> = (|| {
            if connection.is_none() {
                let device = Arc::new(Ups::open(vid, pid)?);
                let identity = query(&device, b"M")?;
                let protocol = match text_reply(&identity)?.trim_end() {
                    "P" => Protocol::Simplified,
                    "V" => {
                        pmv::status(text_reply(&query(&device, b"QS")?)?)?;
                        Protocol::Text(pmv::rating(text_reply(&query(&device, b"F")?)?)?)
                    }
                    _ => {
                        return Err(io::Error::new(
                            io::ErrorKind::InvalidData,
                            "M did not identify PMV",
                        ));
                    }
                };
                connection = Some((device, protocol));
            }
            let (device, protocol) = connection.as_ref().expect("connection initialized");
            let response = query(device, b"QS")?;
            let time = current_time()?;
            let body = match protocol {
                Protocol::Simplified => pmv::simplified_json(&response, &mut capacity, &time)?,
                Protocol::Text(rating) => {
                    let status = pmv::status(text_reply(&response)?)?;
                    let warning = query(device, b"QWS")?;
                    let fault = query(device, b"QFS")?;
                    pmv::json(
                        status,
                        *rating,
                        text_reply(&warning)?,
                        text_reply(&fault)?,
                        &mut capacity,
                        &time,
                    )?
                }
            };
            Ok(Sample {
                body: body.into(),
                updated: Instant::now(),
                device: Arc::clone(device),
            })
        })();
        match result {
            Ok(sample) => {
                let mut latest = latest.lock().expect("latest sample lock");
                if latest.is_none() {
                    eprintln!("live PMV telemetry available for {vid:04x}:{pid:04x}");
                }
                *latest = Some(sample);
                last_error = None;
            }
            Err(error) => {
                *latest.lock().expect("latest sample lock") = None;
                connection = None;
                capacity = pmv::Capacity::default();
                let message = error.to_string();
                if last_error.as_ref() != Some(&message) {
                    eprintln!("PMV telemetry unavailable: {message}");
                    last_error = Some(message);
                }
            }
        }
        thread::sleep(POLL_INTERVAL.saturating_sub(started.elapsed()));
    }
}

fn reply(mut stream: TcpStream, latest: &Latest) -> io::Result<()> {
    let deadline = Instant::now() + Duration::from_secs(1);
    stream.set_write_timeout(Some(Duration::from_secs(1)))?;
    let mut request = [0; 4096];
    let mut used = 0;
    while !request[..used].windows(4).any(|bytes| bytes == b"\r\n\r\n") && used < request.len() {
        let Some(remaining) = deadline.checked_duration_since(Instant::now()) else {
            return Ok(());
        };
        stream.set_read_timeout(Some(remaining.max(Duration::from_millis(1))))?;
        let read = stream.read(&mut request[used..])?;
        if read == 0 {
            return Ok(());
        }
        used += read;
    }
    if !request[..used].windows(4).any(|bytes| bytes == b"\r\n\r\n") {
        return Ok(());
    }
    let first = request[..used]
        .split(|&b| b == b'\n')
        .next()
        .unwrap_or_default();
    let request_line = std::str::from_utf8(first).unwrap_or_default();
    let mut parts = request_line.split_ascii_whitespace();
    let response = match (parts.next(), parts.next(), parts.next(), parts.next()) {
        (Some(method), Some(path), Some("HTTP/1.0" | "HTTP/1.1"), None) => {
            if path != ENDPOINT {
                ("404 Not Found", Arc::from("{\"error\":\"not found\"}"), "")
            } else if method != "GET" {
                (
                    "405 Method Not Allowed",
                    Arc::from("{\"error\":\"method not allowed\"}"),
                    "Allow: GET\r\n",
                )
            } else {
                let latest = latest.lock().expect("latest sample lock");
                match latest.as_ref() {
                    Some(sample)
                        if sample.updated.elapsed() < FRESHNESS && sample.device.connected() =>
                    {
                        ("200 OK", Arc::clone(&sample.body), "")
                    }
                    _ => (
                        "503 Service Unavailable",
                        Arc::from("{\"error\":\"UPS telemetry unavailable\"}"),
                        "Retry-After: 2\r\n",
                    ),
                }
            }
        }
        _ => (
            "400 Bad Request",
            Arc::from("{\"error\":\"invalid request\"}"),
            "",
        ),
    };
    let (status, body, headers) = response;
    write!(
        stream,
        "HTTP/1.1 {status}\r\nContent-Type: application/json\r\nCache-Control: no-store\r\nConnection: close\r\n{headers}Content-Length: {}\r\n\r\n{body}",
        body.len()
    )
}

fn main() -> Result<(), Box<dyn std::error::Error>> {
    let mut id = env::var("LADIS_USB_ID").unwrap_or_else(|_| "0665:5161".into());
    let mut listen = env::var("LADIS_LISTEN").unwrap_or_else(|_| "0.0.0.0:15178".into());
    let mut args = env::args().skip(1);
    while let Some(flag) = args.next() {
        match flag.as_str() {
            "--usb-id" => id = args.next().ok_or("--usb-id requires VID:PID")?,
            "--listen" => listen = args.next().ok_or("--listen requires IP:PORT")?,
            "--help" => {
                println!("Usage: ladis-ups-daemon [--usb-id VID:PID] [--listen IP:PORT]");
                return Ok(());
            }
            _ => return Err(format!("unknown option {flag}").into()),
        }
    }
    let (vid, pid) = id
        .split_once(':')
        .ok_or("expected USB VID:PID in hexadecimal")?;
    let (vid, pid) = (u16::from_str_radix(vid, 16)?, u16::from_str_radix(pid, 16)?);
    let listener = TcpListener::bind(listen.parse::<SocketAddr>()?)?;
    let latest = Latest::default();
    let publisher = Arc::clone(&latest);
    thread::Builder::new()
        .name("usb-poll".into())
        .spawn(move || poll(publisher, vid, pid))?;
    eprintln!("listening on {}", listener.local_addr()?);
    for incoming in listener.incoming() {
        let _ = reply(incoming?, &latest);
    }
    Ok(())
}
