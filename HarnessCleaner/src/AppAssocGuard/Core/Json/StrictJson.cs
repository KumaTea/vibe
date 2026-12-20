using System;
using System.Collections.Generic;
using System.Globalization;
using System.Text;

namespace AppAssocGuard.Core.Json
{
    /// <summary>
    /// Strict RFC 8259 JSON parser and deterministic serializer with zero external dependencies.
    /// Rejects trailing tokens, unterminated strings, and malformed syntax so corrupt journals fail closed.
    /// </summary>
    public static class StrictJson
    {
        public static object Parse(string json)
        {
            if (json == null) throw new FormatException("JSON input is null.");
            Parser parser = new Parser(json);
            object value = parser.ParseValue();
            parser.SkipWhitespace();
            if (!parser.IsEnd)
            {
                throw new FormatException("Unexpected trailing content at position " + parser.Position + ".");
            }
            return value;
        }

        public static Dictionary<string, object> ParseObject(string json)
        {
            object parsed = Parse(json);
            Dictionary<string, object> dict = parsed as Dictionary<string, object>;
            if (dict == null)
            {
                throw new FormatException("Expected root JSON object.");
            }
            return dict;
        }

        public static string Serialize(object value, bool indented = true)
        {
            StringBuilder sb = new StringBuilder();
            WriteValue(sb, value, indented, 0);
            return sb.ToString();
        }

        private static void WriteValue(StringBuilder sb, object value, bool indented, int depth)
        {
            if (value == null)
            {
                sb.Append("null");
                return;
            }

            if (value is bool b)
            {
                sb.Append(b ? "true" : "false");
                return;
            }

            if (value is string s)
            {
                WriteString(sb, s);
                return;
            }

            if (value is int || value is long || value is short || value is byte || value is uint || value is ulong)
            {
                sb.Append(Convert.ToString(value, CultureInfo.InvariantCulture));
                return;
            }

            if (value is double d)
            {
                if (double.IsNaN(d) || double.IsInfinity(d))
                    throw new FormatException("NaN/Infinity cannot be serialized to JSON.");
                sb.Append(d.ToString("R", CultureInfo.InvariantCulture));
                return;
            }

            if (value is decimal dec)
            {
                sb.Append(dec.ToString(CultureInfo.InvariantCulture));
                return;
            }

            IDictionary<string, object> dict = value as IDictionary<string, object>;
            if (dict != null)
            {
                WriteObject(sb, dict, indented, depth);
                return;
            }

            IDictionary<string, string> strDict = value as IDictionary<string, string>;
            if (strDict != null)
            {
                var box = new Dictionary<string, object>(StringComparer.Ordinal);
                foreach (var kv in strDict) box[kv.Key] = kv.Value;
                WriteObject(sb, box, indented, depth);
                return;
            }

            IEnumerable<object> list = value as IEnumerable<object>;
            if (list != null)
            {
                WriteArray(sb, list, indented, depth);
                return;
            }

            IEnumerable<string> strList = value as IEnumerable<string>;
            if (strList != null)
            {
                var boxedList = new List<object>();
                foreach (string item in strList) boxedList.Add(item);
                WriteArray(sb, boxedList, indented, depth);
                return;
            }

            throw new NotSupportedException("Unsupported JSON value type: " + value.GetType().FullName);
        }

        private static void WriteObject(StringBuilder sb, IDictionary<string, object> dict, bool indented, int depth)
        {
            sb.Append('{');
            var keys = new List<string>(dict.Keys);
            // Keep insertion order when indented for readability, or deterministic ordinal sort when compact (used for hashing)
            if (!indented)
            {
                keys.Sort(StringComparer.Ordinal);
            }

            bool first = true;
            foreach (string key in keys)
            {
                if (!first) sb.Append(',');
                first = false;
                if (indented)
                {
                    sb.Append("\r\n");
                    AppendIndent(sb, depth + 1);
                }
                WriteString(sb, key);
                sb.Append(indented ? ": " : ":");
                WriteValue(sb, dict[key], indented, depth + 1);
            }

            if (!first && indented)
            {
                sb.Append("\r\n");
                AppendIndent(sb, depth);
            }
            sb.Append('}');
        }

        private static void WriteArray(StringBuilder sb, IEnumerable<object> items, bool indented, int depth)
        {
            sb.Append('[');
            bool first = true;
            foreach (object item in items)
            {
                if (!first) sb.Append(',');
                first = false;
                if (indented)
                {
                    sb.Append("\r\n");
                    AppendIndent(sb, depth + 1);
                }
                WriteValue(sb, item, indented, depth + 1);
            }

            if (!first && indented)
            {
                sb.Append("\r\n");
                AppendIndent(sb, depth);
            }
            sb.Append(']');
        }

        private static void AppendIndent(StringBuilder sb, int depth)
        {
            for (int i = 0; i < depth; i++) sb.Append("  ");
        }

        private static void WriteString(StringBuilder sb, string s)
        {
            sb.Append('"');
            for (int i = 0; i < s.Length; i++)
            {
                char c = s[i];
                switch (c)
                {
                    case '"': sb.Append("\\\""); break;
                    case '\\': sb.Append("\\\\"); break;
                    case '\b': sb.Append("\\b"); break;
                    case '\f': sb.Append("\\f"); break;
                    case '\n': sb.Append("\\n"); break;
                    case '\r': sb.Append("\\r"); break;
                    case '\t': sb.Append("\\t"); break;
                    default:
                        if (c < 0x20)
                        {
                            sb.Append("\\u");
                            sb.Append(((int)c).ToString("x4", CultureInfo.InvariantCulture));
                        }
                        else
                        {
                            sb.Append(c);
                        }
                        break;
                }
            }
            sb.Append('"');
        }

        public static string GetString(IDictionary<string, object> obj, string key, bool required = false)
        {
            if (obj == null || !obj.TryGetValue(key, out object val) || val == null)
            {
                if (required) throw new FormatException("Missing required string field: " + key);
                return null;
            }
            if (val is string s) return s;
            throw new FormatException("Field '" + key + "' is not a string.");
        }

        public static bool GetBool(IDictionary<string, object> obj, string key, bool defaultValue = false, bool required = false)
        {
            if (obj == null || !obj.TryGetValue(key, out object val) || val == null)
            {
                if (required) throw new FormatException("Missing required boolean field: " + key);
                return defaultValue;
            }
            if (val is bool b) return b;
            throw new FormatException("Field '" + key + "' is not a boolean.");
        }

        public static int GetInt(IDictionary<string, object> obj, string key, int defaultValue = 0, bool required = false)
        {
            if (obj == null || !obj.TryGetValue(key, out object val) || val == null)
            {
                if (required) throw new FormatException("Missing required integer field: " + key);
                return defaultValue;
            }
            if (val is long l) return checked((int)l);
            if (val is int i) return i;
            if (val is double d && Math.Abs(d - Math.Truncate(d)) < double.Epsilon) return checked((int)d);
            throw new FormatException("Field '" + key + "' is not an integer.");
        }

        public static Dictionary<string, object> GetObject(IDictionary<string, object> obj, string key, bool required = false)
        {
            if (obj == null || !obj.TryGetValue(key, out object val) || val == null)
            {
                if (required) throw new FormatException("Missing required object field: " + key);
                return null;
            }
            if (val is Dictionary<string, object> d) return d;
            throw new FormatException("Field '" + key + "' is not a JSON object.");
        }

        public static List<object> GetArray(IDictionary<string, object> obj, string key, bool required = false)
        {
            if (obj == null || !obj.TryGetValue(key, out object val) || val == null)
            {
                if (required) throw new FormatException("Missing required array field: " + key);
                return null;
            }
            if (val is List<object> list) return list;
            throw new FormatException("Field '" + key + "' is not a JSON array.");
        }

        private sealed class Parser
        {
            private readonly string _s;
            private int _pos;

            public int Position => _pos;
            public bool IsEnd => _pos >= _s.Length;

            public Parser(string s)
            {
                _s = s;
                _pos = 0;
            }

            public void SkipWhitespace()
            {
                while (_pos < _s.Length)
                {
                    char c = _s[_pos];
                    if (c == ' ' || c == '\t' || c == '\r' || c == '\n') _pos++;
                    else break;
                }
            }

            public object ParseValue()
            {
                SkipWhitespace();
                if (_pos >= _s.Length) throw new FormatException("Unexpected end of JSON.");
                char c = _s[_pos];
                if (c == '{') return ParseObject();
                if (c == '[') return ParseArray();
                if (c == '"') return ParseString();
                if (c == 't') return ParseLiteral("true", true);
                if (c == 'f') return ParseLiteral("false", false);
                if (c == 'n') return ParseLiteral("null", null);
                if (c == '-' || (c >= '0' && c <= '9')) return ParseNumber();
                throw new FormatException("Unexpected character '" + c + "' at position " + _pos + ".");
            }

            private Dictionary<string, object> ParseObject()
            {
                Expect('{');
                var dict = new Dictionary<string, object>(StringComparer.Ordinal);
                SkipWhitespace();
                if (!IsEnd && _s[_pos] == '}')
                {
                    _pos++;
                    return dict;
                }

                while (true)
                {
                    SkipWhitespace();
                    if (IsEnd || _s[_pos] != '"')
                        throw new FormatException("Expected property name string at position " + _pos + ".");
                    string key = ParseString();
                    SkipWhitespace();
                    Expect(':');
                    object val = ParseValue();
                    dict[key] = val;
                    SkipWhitespace();
                    if (IsEnd) throw new FormatException("Unterminated JSON object.");
                    if (_s[_pos] == ',')
                    {
                        _pos++;
                        continue;
                    }
                    if (_s[_pos] == '}')
                    {
                        _pos++;
                        break;
                    }
                    throw new FormatException("Expected ',' or '}' at position " + _pos + ".");
                }
                return dict;
            }

            private List<object> ParseArray()
            {
                Expect('[');
                var list = new List<object>();
                SkipWhitespace();
                if (!IsEnd && _s[_pos] == ']')
                {
                    _pos++;
                    return list;
                }

                while (true)
                {
                    object val = ParseValue();
                    list.Add(val);
                    SkipWhitespace();
                    if (IsEnd) throw new FormatException("Unterminated JSON array.");
                    if (_s[_pos] == ',')
                    {
                        _pos++;
                        continue;
                    }
                    if (_s[_pos] == ']')
                    {
                        _pos++;
                        break;
                    }
                    throw new FormatException("Expected ',' or ']' at position " + _pos + ".");
                }
                return list;
            }

            private string ParseString()
            {
                Expect('"');
                StringBuilder sb = new StringBuilder();
                while (_pos < _s.Length)
                {
                    char c = _s[_pos++];
                    if (c == '"') return sb.ToString();
                    if (c < 0x20) throw new FormatException("Unescaped control character in JSON string.");
                    if (c == '\\')
                    {
                        if (_pos >= _s.Length) throw new FormatException("Unterminated escape sequence.");
                        char esc = _s[_pos++];
                        switch (esc)
                        {
                            case '"': sb.Append('"'); break;
                            case '\\': sb.Append('\\'); break;
                            case '/': sb.Append('/'); break;
                            case 'b': sb.Append('\b'); break;
                            case 'f': sb.Append('\f'); break;
                            case 'n': sb.Append('\n'); break;
                            case 'r': sb.Append('\r'); break;
                            case 't': sb.Append('\t'); break;
                            case 'u':
                                if (_pos + 4 > _s.Length) throw new FormatException("Invalid unicode escape.");
                                string hex = _s.Substring(_pos, 4);
                                if (!int.TryParse(hex, NumberStyles.HexNumber, CultureInfo.InvariantCulture, out int code))
                                    throw new FormatException("Invalid hex in unicode escape: " + hex);
                                sb.Append((char)code);
                                _pos += 4;
                                break;
                            default:
                                throw new FormatException("Invalid escape character '\\" + esc + "'.");
                        }
                    }
                    else
                    {
                        sb.Append(c);
                    }
                }
                throw new FormatException("Unterminated JSON string.");
            }

            private object ParseLiteral(string literal, object value)
            {
                if (_pos + literal.Length > _s.Length || string.CompareOrdinal(_s, _pos, literal, 0, literal.Length) != 0)
                {
                    throw new FormatException("Invalid token at position " + _pos + ".");
                }
                _pos += literal.Length;
                return value;
            }

            private object ParseNumber()
            {
                int start = _pos;
                bool isFloat = false;
                if (_s[_pos] == '-') _pos++;
                if (_pos >= _s.Length) throw new FormatException("Invalid number.");
                if (_s[_pos] == '0')
                {
                    _pos++;
                }
                else if (_s[_pos] >= '1' && _s[_pos] <= '9')
                {
                    while (_pos < _s.Length && _s[_pos] >= '0' && _s[_pos] <= '9') _pos++;
                }
                else
                {
                    throw new FormatException("Invalid number at position " + _pos + ".");
                }

                if (_pos < _s.Length && _s[_pos] == '.')
                {
                    isFloat = true;
                    _pos++;
                    int fracStart = _pos;
                    while (_pos < _s.Length && _s[_pos] >= '0' && _s[_pos] <= '9') _pos++;
                    if (_pos == fracStart) throw new FormatException("Invalid fraction in number.");
                }

                if (_pos < _s.Length && (_s[_pos] == 'e' || _s[_pos] == 'E'))
                {
                    isFloat = true;
                    _pos++;
                    if (_pos < _s.Length && (_s[_pos] == '+' || _s[_pos] == '-')) _pos++;
                    int expStart = _pos;
                    while (_pos < _s.Length && _s[_pos] >= '0' && _s[_pos] <= '9') _pos++;
                    if (_pos == expStart) throw new FormatException("Invalid exponent in number.");
                }

                string token = _s.Substring(start, _pos - start);
                if (!isFloat && long.TryParse(token, NumberStyles.Integer, CultureInfo.InvariantCulture, out long l))
                {
                    return l;
                }
                if (double.TryParse(token, NumberStyles.Float, CultureInfo.InvariantCulture, out double d))
                {
                    return d;
                }
                throw new FormatException("Failed to parse number: " + token);
            }

            private void Expect(char expected)
            {
                if (_pos >= _s.Length || _s[_pos] != expected)
                {
                    throw new FormatException("Expected '" + expected + "' at position " + _pos + ".");
                }
                _pos++;
            }
        }
    }
}
