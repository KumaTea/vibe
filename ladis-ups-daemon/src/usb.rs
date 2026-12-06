use std::ffi::{c_int, c_ulong, c_void};
use std::fs::{File, OpenOptions, read_dir};
use std::io::{self, Read};
use std::mem::size_of;
use std::os::fd::AsRawFd;

const REPORT: usize = 8;
const INPUT: u32 = 0x81;

#[repr(C)]
struct Control {
    request_type: u8,
    request: u8,
    value: u16,
    index: u16,
    length: u16,
    timeout: u32,
    data: *mut c_void,
}

#[repr(C)]
struct Bulk {
    endpoint: u32,
    length: u32,
    timeout: u32,
    data: *mut c_void,
}

#[repr(C)]
struct DisconnectClaim {
    interface: u32,
    flags: u32,
    driver: [u8; 256],
}

unsafe extern "C" {
    fn ioctl(fd: c_int, request: c_ulong, ...) -> c_int;
}

// x86_64 Linux _IOC encoding and linux/usbdevice_fs.h request numbers.
fn request<T>(direction: c_ulong, number: c_ulong) -> c_ulong {
    (direction << 30) | ((size_of::<T>() as c_ulong) << 16) | (0x55 << 8) | number
}

fn usb_ioctl<T>(
    file: &File,
    direction: c_ulong,
    number: c_ulong,
    arg: &mut T,
) -> io::Result<usize> {
    // The request encodes T's size. All USB operations here complete synchronously.
    let n = unsafe {
        ioctl(
            file.as_raw_fd(),
            request::<T>(direction, number),
            arg as *mut T,
        )
    };
    if n < 0 {
        return Err(io::Error::last_os_error());
    }
    Ok(n as usize)
}

pub struct Ups(File);

impl Ups {
    pub fn connected(&self) -> bool {
        // USBDEVFS_GET_SPEED has no argument. A disconnected fd returns ENODEV.
        (unsafe { ioctl(self.0.as_raw_fd(), request::<()>(0, 31)) }) > 0
    }

    pub fn open(vid: u16, pid: u16) -> io::Result<Self> {
        let mut matches = Vec::new();
        for bus in read_dir("/dev/bus/usb")? {
            for node in read_dir(bus?.path())? {
                let path = node?.path();
                let Ok(mut reader) = File::open(&path) else {
                    continue;
                };
                let mut bytes = [0; 18];
                if reader.read_exact(&mut bytes).is_ok()
                    && bytes[0..2] == [18, 1]
                    && bytes[8..10] == vid.to_le_bytes()
                    && bytes[10..12] == pid.to_le_bytes()
                {
                    matches.push(path);
                }
            }
        }
        let [path] = matches.as_slice() else {
            return Err(io::Error::other(format!(
                "expected one visible {vid:04x}:{pid:04x} UPS, found {}",
                matches.len()
            )));
        };
        let mut file = OpenOptions::new().read(true).write(true).open(path)?;
        let mut bytes = [0; 18];
        file.read_exact(&mut bytes)?;
        if bytes[8..10] != vid.to_le_bytes() || bytes[10..12] != pid.to_le_bytes() {
            return Err(io::Error::other("USB node changed during discovery"));
        }
        let mut interface = 0_u32;
        if let Err(error) = usb_ioctl(&file, 2, 15, &mut interface) {
            if error.raw_os_error() != Some(16) {
                return Err(io::Error::other(format!("claim interface 0: {error}")));
            }
            // Detach only usbhid. A userspace owner still claiming it will give EBUSY.
            let mut claim = DisconnectClaim {
                interface: 0,
                flags: 1,
                driver: [0; 256],
            };
            claim.driver[..6].copy_from_slice(b"usbhid");
            usb_ioctl(&file, 2, 27, &mut claim).map_err(|err| {
                io::Error::other(format!("detach usbhid and claim interface 0: {err}"))
            })?;
        }
        usb_ioctl(&file, 2, 4, &mut [0_u32, 0])?;
        usb_ioctl(&file, 2, 21, &mut { INPUT })?;
        Ok(Self(file))
    }

    pub fn query(&self, command: &[u8]) -> io::Result<Vec<u8>> {
        let mut report = [0; REPORT];
        report[..command.len()].copy_from_slice(command);
        report[command.len()] = b'\r';
        let mut control = Control {
            request_type: 0x21,
            request: 9,
            value: 0x0200,
            index: 0,
            length: REPORT as u16,
            timeout: 500,
            data: report.as_mut_ptr().cast(),
        };
        if usb_ioctl(&self.0, 3, 0, &mut control)? != REPORT {
            return Err(io::Error::other("short HID output report"));
        }

        let mut response = Vec::new();
        while response.len() < 256 {
            let mut transfer = Bulk {
                endpoint: INPUT,
                length: REPORT as u32,
                timeout: 400,
                data: report.as_mut_ptr().cast(),
            };
            // USBDEVFS_BULK submits an interrupt URB for an interrupt endpoint.
            let n = usb_ioctl(&self.0, 3, 2, &mut transfer)?;
            if n == 0 {
                return Err(io::Error::other("empty HID input report"));
            }
            for &byte in &report[..n] {
                match byte {
                    b'\r' if !response.is_empty() => return Ok(response),
                    b'\r' => return Err(io::Error::other("empty HID response")),
                    _ => response.push(byte),
                }
            }
        }
        Err(io::Error::other("unterminated HID response"))
    }
}
