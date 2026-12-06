use std::io;
use std::time::{Duration, Instant};

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Mode {
    Line,
    Battery,
    BatteryTest,
    Standby,
    Fault,
}

impl Mode {
    fn name(self) -> &'static str {
        match self {
            Self::Line => "Line mode",
            Self::Battery => "Battery mode",
            Self::BatteryTest => "Battery test mode",
            Self::Standby => "Standby mode",
            Self::Fault => "Fault mode",
        }
    }
}

pub struct Status<'a> {
    input: &'a str,
    output: &'a str,
    output_voltage: f64,
    load: &'a str,
    load_percent: u32,
    frequency: &'a str,
    battery: &'a str,
    battery_voltage: f32,
    bits: &'a str,
}

fn invalid(field: &str) -> io::Error {
    io::Error::new(io::ErrorKind::InvalidData, format!("invalid PMV {field}"))
}

fn decimal(field: &str, max: f64) -> io::Result<f64> {
    if !field.bytes().all(|b| b.is_ascii_digit() || b == b'.') {
        return Err(invalid("decimal field"));
    }
    let value = field.parse::<f64>().map_err(|_| invalid("decimal field"))?;
    if !value.is_finite() || value > max {
        return Err(invalid("decimal range"));
    }
    Ok(value)
}

pub fn rating(reply: &str) -> io::Result<f64> {
    let prefix = reply.as_bytes().first().copied().unwrap_or_default();
    let Some(frame) = reply.get(1..) else {
        return Err(invalid("F header"));
    };
    let fields: Vec<_> = frame.split_ascii_whitespace().collect();
    let [voltage, current, battery, frequency] = fields.as_slice() else {
        let negative = matches!(reply, "(NAK" | "(N" | "(OK");
        return Err(invalid(&format!(
            "F layout (prefix 0x{prefix:02x}, {} fields, negative/ack={negative})",
            fields.len()
        )));
    };
    let voltage = decimal(voltage, 500.0)?;
    decimal(current, 9999.0)?;
    decimal(battery, 500.0)?;
    decimal(frequency, 100.0)?;
    if voltage < 1.0 {
        return Err(invalid("F voltage"));
    }
    Ok(voltage)
}

pub fn status(reply: &str) -> io::Result<Status<'_>> {
    let data = reply
        .strip_prefix('(')
        .ok_or_else(|| invalid("QS header"))?;
    let fields: Vec<_> = data.split_ascii_whitespace().collect();
    let [
        input,
        _fault_voltage,
        output,
        load,
        frequency,
        battery,
        _unused,
        bits,
    ] = fields.as_slice()
    else {
        return Err(invalid("QS layout"));
    };
    decimal(input, 500.0)?;
    let output_voltage = decimal(output, 500.0)?;
    decimal(frequency, 100.0)?;
    decimal(battery, 500.0)?;
    let battery_voltage = battery.parse::<f32>().map_err(|_| invalid("QS battery"))?;
    if battery_voltage <= 0.0 {
        return Err(invalid("QS battery"));
    }
    let load_percent = load.parse::<u32>().map_err(|_| invalid("QS load"))?;
    if !load.bytes().all(|b| b.is_ascii_digit()) || load_percent > 999 {
        return Err(invalid("QS load"));
    }
    if bits.len() != 8 || !bits.bytes().all(|b| matches!(b, b'0' | b'1')) {
        return Err(invalid("QS status bits"));
    }
    Ok(Status {
        input,
        output,
        output_voltage,
        load,
        load_percent,
        frequency,
        battery,
        battery_voltage,
        bits,
    })
}

// Separate the wire fields before unescaping their reserved bytes. Each
// escape encodes one byte, so the decoded field widths are fixed.
fn binary_field<const N: usize>(mut wire: &[u8]) -> io::Result<[u8; N]> {
    let mut decoded = [0; N];
    for byte in &mut decoded {
        *byte = match wire {
            [0x28, code @ 0..=4, rest @ ..] => {
                wire = rest;
                [0x0d, 0x11, 0x13, 0x0a, 0x20][usize::from(*code)]
            }
            [value, rest @ ..] if *value != b'\r' => {
                wire = rest;
                *value
            }
            _ => return Err(invalid("binary QS field")),
        };
    }
    if !wire.is_empty() {
        return Err(invalid("binary QS field width"));
    }
    Ok(decoded)
}

pub fn simplified_json(reply: &[u8], capacity: &mut Capacity, time: &str) -> io::Result<String> {
    let data = reply
        .strip_prefix(b"#")
        .ok_or_else(|| invalid("binary QS header"))?;
    let fields: Vec<_> = data.split(|&byte| byte == b' ').collect();
    let [
        input,
        input_scale,
        output,
        output_scale,
        load,
        divisor,
        numerator,
        battery,
        battery_scale,
        flags,
    ] = fields.as_slice()
    else {
        return Err(invalid("binary QS layout"));
    };

    let voltage = |value, scale| -> io::Result<String> {
        let raw = u32::from(u16::from_be_bytes(binary_field(value)?));
        let [scale] = binary_field(scale)?;
        let q8 = raw * u32::from(scale) / 51;
        if scale == 0 || q8 > 500 * 256 {
            return Err(invalid("binary QS voltage"));
        }
        // Java rounds the value to one decimal place before using it for mode.
        let tenths = (q8 * 10 + 128) / 256;
        Ok(format!("{}.{}", tenths / 10, tenths % 10))
    };
    let input = voltage(input, input_scale)?;
    let output = voltage(output, output_scale)?;
    let [load] = binary_field(load)?;
    let divisor = u16::from_be_bytes(binary_field(divisor)?);
    let [hi, mid, lo] = binary_field(numerator)?;
    if divisor == 0 {
        return Err(invalid("binary QS frequency divisor"));
    }
    let numerator = u32::from_be_bytes([0, hi, mid, lo]);
    let hz = numerator as f32 / f32::from(divisor);
    let frequency = format!("{:.1}", f64::from(hz.min(99.9)));
    let [battery] = binary_field(battery)?;
    let [battery_scale] = binary_field(battery_scale)?;
    let battery = format!(
        "{:.1}",
        f32::from(battery) * f32::from(battery_scale) / 510.0
    );
    let [flags] = binary_field(flags)?;

    // Preserve the same strict telemetry checks and capacity calculation as
    // the ASCII protocol by passing the decoded fields to the shared parser.
    let frame = format!("({input} 0 {output} {load:03} {frequency} {battery} 0 {flags:08b}");
    let status = status(&frame)?;
    Ok(render_json(
        status, 220.0, "----", "----", capacity, time, true,
    ))
}

#[derive(Default)]
pub struct Capacity {
    charge: Option<(u32, Instant)>,
    samples: Option<[u32; 10]>,
    previous_mode: Option<Mode>,
}

impl Capacity {
    fn calculate(&mut self, pack: f32, load: u32, mode: Mode, now: Instant) -> u32 {
        let per_battery = match pack {
            v if v < 15.0 => v,
            v if v <= 30.0 => v / 2.0,
            v if v <= 45.0 => v / 3.0,
            v if v <= 60.0 => v / 4.0,
            v => v,
        } as f64;
        let raw = match mode {
            Mode::Line | Mode::Standby if per_battery >= 13.5 => 100,
            Mode::Line | Mode::Standby if per_battery >= 13.3 => {
                let (percent, since) = self.charge.get_or_insert((90, now));
                if *percent < 100 && now.duration_since(*since) >= Duration::from_secs(720) {
                    *percent += 1;
                    *since = now;
                }
                *percent
            }
            Mode::Line | Mode::Standby => (90.0 * (per_battery - 11.6) / 1.7) as u32,
            Mode::Battery | Mode::BatteryTest => {
                self.charge = None;
                let span = if load < 20 { 3.0 } else { 2.5 };
                (100.0 * (per_battery - 10.2) / span) as u32
            }
            Mode::Fault => 0,
        }
        .min(100);
        let Some(samples) = self.samples.as_mut() else {
            self.samples = Some([raw; 10]);
            return raw;
        };
        // The Java setter averages the ten previous values, then inserts the new one.
        let average = samples.iter().sum::<u32>() / 10;
        samples.rotate_left(1);
        samples[9] = raw;
        average
    }
}

pub fn json(
    status: Status<'_>,
    rating: f64,
    warning: &str,
    fault: &str,
    capacity: &mut Capacity,
    time: &str,
) -> io::Result<String> {
    let warning = match warning.trim_end() {
        "(OK" | "(NAK" => "----",
        value => {
            let value = value
                .strip_prefix('(')
                .ok_or_else(|| invalid("QWS header"))?;
            if value.is_empty() || !value.bytes().all(|byte| matches!(byte, b'0' | b'1')) {
                return Err(invalid("QWS status"));
            }
            if value.starts_with('1') { "a0" } else { "----" }
        }
    };
    let fault = match fault.trim_end() {
        "(OK" | "(NAK" | "(00" => "----",
        value => {
            let value = value
                .strip_prefix('(')
                .ok_or_else(|| invalid("QFS header"))?;
            if value.len() != 2 || !value.bytes().all(|byte| byte.is_ascii_digit()) {
                return Err(invalid("QFS code"));
            }
            value
        }
    };

    Ok(render_json(
        status, rating, warning, fault, capacity, time, false,
    ))
}

fn render_json(
    status: Status<'_>,
    rating: f64,
    warning: &str,
    fault: &str,
    capacity: &mut Capacity,
    time: &str,
    simplified: bool,
) -> String {
    let bits = status.bits.as_bytes();
    let fault_active = bits[3] == b'1';
    let base_mode = if status.output_voltage < 20.0 {
        if fault_active {
            capacity.previous_mode.unwrap_or(Mode::Fault)
        } else {
            Mode::Standby
        }
    } else if bits[0] == b'1' {
        Mode::Battery
    } else if bits[5] == b'1' {
        Mode::BatteryTest
    } else {
        Mode::Line
    };
    let mode = if fault_active { Mode::Fault } else { base_mode };
    let percent = capacity.calculate(
        status.battery_voltage,
        status.load_percent,
        base_mode,
        Instant::now(),
    );
    capacity.previous_mode = Some(mode);
    let morphology = if bits[4] == b'1' {
        "line-interactive"
    } else {
        "on-line"
    };
    let buzzer = bits[7] == b'1';
    let frequency = if simplified {
        match mode {
            Mode::Standby | Mode::Fault => "0",
            Mode::Battery
                if status
                    .frequency
                    .parse::<f32>()
                    .expect("frequency validated")
                    < 58.0 =>
            {
                "50"
            }
            Mode::Battery => "60",
            _ => status.frequency,
        }
    } else {
        status.frequency
    };
    format!(
        concat!(
            "{{\"workInfo\":{{",
            "\"workMode\":\"{}\",\"batteryCapacity\":{},\"outputLoadPercent\":\"{}\",",
            "\"inputVoltage\":\"{}\",\"outputVoltage\":\"{}\",\"outputFrequency\":\"{}\",",
            "\"batteryVoltage\":\"{}\",\"outputRatingVoltage\":{},\"buzzerCtrl\":{},",
            "\"temperature\":\"0\",\"temperatureView\":\"0\",\"inputFrequency\":\"----\",",
            "\"warnings\":[\"{}\"],\"faultType\":\"{}:[fault.{}]\",\"shutdownActive\":false,",
            "\"currentTime\":{},\"ptid\":\"PMV\",\"upsType\":\"P\",",
            "\"morphological\":\"{}\",\"ioPhase\":\"1/1\",\"statusBits\":\"{}\"",
            "}}}}"
        ),
        mode.name(),
        percent,
        status.load,
        status.input,
        status.output,
        frequency,
        status.battery,
        rating,
        buzzer,
        warning,
        fault,
        fault,
        time,
        morphology,
        status.bits,
    )
}

#[cfg(test)]
mod tests {
    use super::*;

    const LIVE_FRAMES: [&str; 4] = [
        "23 6c 01 20 6c 20 6c 01 20 6c 20 1a 20 5f eb 20 28 02 12 d0 20 e6 20 1e 20 09 0d",
        "23 6c 01 20 6c 20 6c 01 20 6c 20 1b 20 5f ed 20 28 02 12 d0 20 e6 20 1e 20 09 0d",
        "23 6c 01 20 6c 20 6d 00 20 6c 20 19 20 5f ef 20 28 02 12 d0 20 e6 20 1e 20 09 0d",
        "23 6c 01 20 6c 20 6c 01 20 6c 20 1c 20 5f f0 20 28 02 12 d0 20 e6 20 1e 20 09 0d",
    ];

    fn live_frame(hex: &str) -> Vec<u8> {
        let mut bytes: Vec<_> = hex
            .split_ascii_whitespace()
            .map(|byte| u8::from_str_radix(byte, 16).unwrap())
            .collect();
        assert_eq!(bytes.pop(), Some(b'\r'));
        bytes
    }

    #[test]
    fn simplified_status_decodes_all_captured_frames() {
        let mut capacity = Capacity::default();
        for ((hex, load), output) in LIVE_FRAMES
            .into_iter()
            .zip(["026", "027", "025", "028"])
            .zip(["228.7", "228.7", "230.8", "228.7"])
        {
            let body = simplified_json(&live_frame(hex), &mut capacity, "{}").unwrap();
            assert_eq!(
                body,
                format!(
                    concat!(
                        "{{\"workInfo\":{{\"workMode\":\"Line mode\",\"batteryCapacity\":100,",
                        "\"outputLoadPercent\":\"{}\",\"inputVoltage\":\"228.7\",\"outputVoltage\":\"{}\",",
                        "\"outputFrequency\":\"50.9\",\"batteryVoltage\":\"13.5\",\"outputRatingVoltage\":220,",
                        "\"buzzerCtrl\":true,\"temperature\":\"0\",\"temperatureView\":\"0\",\"inputFrequency\":\"----\",",
                        "\"warnings\":[\"----\"],\"faultType\":\"----:[fault.----]\",\"shutdownActive\":false,",
                        "\"currentTime\":{{}},\"ptid\":\"PMV\",\"upsType\":\"P\",\"morphological\":\"line-interactive\",",
                        "\"ioPhase\":\"1/1\",\"statusBits\":\"00001001\"}}}}"
                    ),
                    load, output
                )
            );
        }
    }

    #[test]
    fn simplified_status_rejects_bad_samples_and_reports_battery_mode() {
        let mut frame = live_frame(LIVE_FRAMES[0]);
        let mut capacity = Capacity::default();
        for len in 0..frame.len() {
            assert!(simplified_json(&frame[..len], &mut capacity, "{}").is_err());
        }
        assert!(simplified_json(b"N", &mut capacity, "{}").is_err());
        let flags = frame.len() - 1;
        frame[flags] |= 0x80;
        let body = simplified_json(&frame, &mut capacity, "{}").unwrap();
        assert!(body.contains("\"workMode\":\"Battery mode\""));
        frame[13..15].fill(0);
        assert!(simplified_json(&frame, &mut capacity, "{}").is_err());
    }

    #[test]
    fn capacity_uses_viewpower_thresholds_and_previous_ten_samples() {
        let now = Instant::now();
        let mut capacity = Capacity::default();
        assert_eq!(capacity.calculate(13.5, 26, Mode::Line, now), 100);
        assert_eq!(capacity.calculate(10.7, 26, Mode::Battery, now), 100);
        for _ in 0..9 {
            capacity.calculate(10.7, 26, Mode::Battery, now);
        }
        assert_eq!(capacity.calculate(10.7, 26, Mode::Battery, now), 19);
        let mut low_load = Capacity::default();
        assert_eq!(low_load.calculate(21.4, 19, Mode::Battery, now), 16);
        let mut charging = Capacity::default();
        assert_eq!(charging.calculate(13.4, 26, Mode::Line, now), 90);
        charging.calculate(13.4, 26, Mode::Line, now + Duration::from_secs(720));
        assert_eq!(charging.charge.unwrap().0, 91);
    }

    #[test]
    fn strict_status_parsing_and_json_types() {
        let main = "(228.7 228.7 228.7 026 50.8 13.5 00.0 ";
        for (bits, mode) in [
            ("00001001", "Line mode"),
            ("10001001", "Battery mode"),
            ("00001101", "Battery test mode"),
            ("00011001", "Fault mode"),
        ] {
            let frame = format!("{main}{bits}");
            let body = json(
                status(&frame).unwrap(),
                220.0,
                "(OK",
                "(OK",
                &mut Capacity::default(),
                "{}",
            )
            .unwrap();
            assert!(body.contains(&format!("\"workMode\":\"{mode}\"")));
            assert!(body.contains("\"outputLoadPercent\":\"026\""));
        }
        assert!(status(&format!("{main}00001")).is_err());
        assert!(status("(228.7 228.7 228.7 026 50.8 0.0 00.0 00001001").is_err());
        assert!(status("(NAK").is_err());
        assert_eq!(rating("#220.0 003 12.0 50.0").unwrap(), 220.0);
        assert_eq!(rating("(220.0 003 12.0 50.0").unwrap(), 220.0);
        assert!(rating("(NAK").is_err());
    }
}
