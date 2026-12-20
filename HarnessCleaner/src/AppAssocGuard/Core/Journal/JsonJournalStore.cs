using System;
using System.Collections.Generic;
using System.IO;
using System.Linq;
using System.Security.Cryptography;
using System.Text;
using AppAssocGuard.Core.Abstractions;
using AppAssocGuard.Core.Json;
using AppAssocGuard.Core.Models;
using AppAssocGuard.Core.Rules;

namespace AppAssocGuard.Core.Journal
{
    public sealed class JournalValidationException : Exception
    {
        public JournalValidationException(string message) : base(message) { }
        public JournalValidationException(string message, Exception inner) : base(message, inner) { }
    }

    public sealed class JsonJournalStore
    {
        private readonly IFileSystem _fs;

        public JsonJournalStore(IFileSystem fs)
        {
            _fs = fs ?? throw new ArgumentNullException(nameof(fs));
        }

        public string GetDefaultJournalDirectory(IEnvironmentContext env)
        {
            string baseDir = !string.IsNullOrEmpty(env.LocalAppDataPath)
                ? env.LocalAppDataPath
                : Path.Combine(env.UserProfilePath ?? ".", "AppData", "Local");
            return Path.Combine(baseDir, "AppAssocGuard", "Journals");
        }

        public string BuildJournalFilePath(string directory, string journalId)
        {
            string safeId = (journalId ?? "journal").Replace(":", "-").Replace("\\", "_").Replace("/", "_");
            return Path.Combine(directory, safeId + ".journal.json");
        }

        public void SaveAndVerify(string filePath, JournalDocument doc)
        {
            if (string.IsNullOrWhiteSpace(filePath)) throw new ArgumentNullException(nameof(filePath));
            if (doc == null) throw new ArgumentNullException(nameof(doc));

            string dir = Path.GetDirectoryName(filePath);
            if (!string.IsNullOrEmpty(dir))
            {
                _fs.EnsurePrivateDirectory(dir);
            }

            doc.SchemaVersion = JournalDocument.CurrentSchemaVersion;
            doc.IntegritySha256 = ComputeIntegritySha256(doc);

            string json = SerializeDocument(doc, indented: true);
            _fs.WriteAllTextAtomic(filePath, json);

            // Read back and verify integrity before returning
            string readBack = _fs.ReadAllText(filePath);
            JournalDocument parsed = DeserializeAndVerifyIntegrity(readBack);
            if (!string.Equals(parsed.IntegritySha256, doc.IntegritySha256, StringComparison.OrdinalIgnoreCase) ||
                !string.Equals(parsed.JournalId, doc.JournalId, StringComparison.Ordinal) ||
                parsed.Entries.Count != doc.Entries.Count)
            {
                throw new JournalValidationException("事务日志回读完整性校验失败，已中止写入操作。");
            }
        }

        public JournalDocument LoadAndValidateForHost(string filePath, IEnvironmentContext env)
        {
            if (string.IsNullOrWhiteSpace(filePath) || !_fs.FileExists(filePath))
            {
                throw new JournalValidationException("事务日志文件不存在: " + filePath);
            }

            string json = _fs.ReadAllText(filePath);
            JournalDocument doc = DeserializeAndVerifyIntegrity(json);

            if (!string.Equals(doc.SchemaVersion, JournalDocument.CurrentSchemaVersion, StringComparison.Ordinal))
            {
                throw new JournalValidationException("不支持的事务日志 Schema 版本: " + doc.SchemaVersion);
            }

            if (env != null)
            {
                if (!string.Equals(doc.UserSid, env.CurrentUserSid, StringComparison.OrdinalIgnoreCase))
                {
                    throw new JournalValidationException(
                        "拒绝执行跨用户事务日志：日志 SID=" + doc.UserSid + "，当前用户 SID=" + env.CurrentUserSid);
                }

                if (!string.Equals(doc.MachineName, env.MachineName, StringComparison.OrdinalIgnoreCase))
                {
                    throw new JournalValidationException(
                        "拒绝执行跨机器事务日志：日志主机=" + doc.MachineName + "，当前主机=" + env.MachineName);
                }
            }

            // Every entry in a journal MUST still satisfy the hardcoded safety denylist!
            foreach (JournalEntry entry in doc.Entries)
            {
                if (!string.Equals(entry.Action, "DeleteValue", StringComparison.Ordinal))
                {
                    throw new JournalValidationException("事务日志包含不支持的操作类型: " + entry.Action);
                }

                var safety = ProtectedPathDenylist.ValidateValueMutation(entry.Hive, entry.SubKeyPath, entry.ValueName);
                if (!safety.IsAllowed)
                {
                    throw new JournalValidationException(
                        "事务日志条目 " + entry.OperationId + " 触发保护红线，拒绝加载: " + safety.DenialReason);
                }
            }

            return doc;
        }

        public List<string> ListJournalFiles(string directory)
        {
            if (string.IsNullOrWhiteSpace(directory) || !_fs.DirectoryExists(directory))
            {
                return new List<string>();
            }
            return _fs.GetFiles(directory, "*.journal.json")
                .OrderByDescending(f => f, StringComparer.OrdinalIgnoreCase)
                .ToList();
        }

        public static string ComputeIntegritySha256(JournalDocument doc)
        {
            Dictionary<string, object> payload = ToDictionary(doc, includeIntegrityHash: false);
            string canonical = StrictJson.Serialize(payload, indented: false);
            using (SHA256 sha = SHA256.Create())
            {
                byte[] hash = sha.ComputeHash(Encoding.UTF8.GetBytes(canonical));
                return BitConverter.ToString(hash).Replace("-", string.Empty).ToLowerInvariant();
            }
        }

        public static string SerializeDocument(JournalDocument doc, bool indented)
        {
            Dictionary<string, object> payload = ToDictionary(doc, includeIntegrityHash: true);
            return StrictJson.Serialize(payload, indented);
        }

        public static JournalDocument DeserializeAndVerifyIntegrity(string json)
        {
            Dictionary<string, object> root;
            try
            {
                root = StrictJson.ParseObject(json);
            }
            catch (Exception ex)
            {
                throw new JournalValidationException("事务日志 JSON 格式损坏: " + ex.Message, ex);
            }

            JournalDocument doc = FromDictionary(root);
            string expectedHash = ComputeIntegritySha256(doc);
            if (string.IsNullOrWhiteSpace(doc.IntegritySha256) ||
                !string.Equals(doc.IntegritySha256, expectedHash, StringComparison.OrdinalIgnoreCase))
            {
                throw new JournalValidationException("事务日志 SHA-256 完整性校验失败（文件可能已损坏或被篡改）。");
            }
            return doc;
        }

        private static Dictionary<string, object> ToDictionary(JournalDocument doc, bool includeIntegrityHash)
        {
            var entriesList = new List<object>();
            foreach (JournalEntry e in doc.Entries)
            {
                entriesList.Add(new Dictionary<string, object>
                {
                    { "sequence", e.Sequence },
                    { "operationId", e.OperationId ?? string.Empty },
                    { "routeId", e.RouteId ?? string.Empty },
                    { "productId", e.ProductId ?? string.Empty },
                    { "groupId", e.GroupId ?? string.Empty },
                    { "extension", e.Extension ?? string.Empty },
                    { "progId", e.ProgId ?? string.Empty },
                    { "action", e.Action ?? "DeleteValue" },
                    { "hive", e.Hive.ToString() },
                    { "view", e.View.ToString() },
                    { "subKeyPath", e.SubKeyPath ?? string.Empty },
                    { "valueName", e.ValueName ?? string.Empty },
                    { "preimage", ImageToDict(e.Preimage) },
                    { "expectedPostimage", ImageToDict(e.ExpectedPostimage) },
                    { "state", e.State.ToString() },
                    { "errorMessage", e.ErrorMessage },
                    { "updatedUtc", e.UpdatedUtc }
                });
            }

            var prodVersions = new Dictionary<string, object>();
            if (doc.ProductVersions != null)
            {
                foreach (var kv in doc.ProductVersions.OrderBy(k => k.Key, StringComparer.OrdinalIgnoreCase))
                {
                    prodVersions[kv.Key] = kv.Value;
                }
            }

            var root = new Dictionary<string, object>
            {
                { "schemaVersion", doc.SchemaVersion ?? JournalDocument.CurrentSchemaVersion },
                { "journalId", doc.JournalId ?? string.Empty },
                { "planId", doc.PlanId ?? string.Empty },
                { "createdUtc", doc.CreatedUtc ?? string.Empty },
                { "toolVersion", doc.ToolVersion ?? string.Empty },
                { "ruleVersion", doc.RuleVersion ?? string.Empty },
                { "machineName", doc.MachineName ?? string.Empty },
                { "userSid", doc.UserSid ?? string.Empty },
                { "osVersion", doc.OsVersion ?? string.Empty },
                { "osBuild", doc.OsBuild },
                { "productVersions", prodVersions },
                { "status", doc.Status.ToString() },
                { "entries", entriesList }
            };

            if (includeIntegrityHash)
            {
                root["integritySha256"] = doc.IntegritySha256 ?? string.Empty;
            }
            return root;
        }

        private static Dictionary<string, object> ImageToDict(RegistryStateImage img)
        {
            if (img == null) return null;
            return new Dictionary<string, object>
            {
                { "keyExists", img.KeyExists },
                { "valueExists", img.ValueExists },
                { "kind", img.Kind.ToString() },
                { "rawBytesBase64", img.RawBytesBase64 }
            };
        }

        private static JournalDocument FromDictionary(Dictionary<string, object> root)
        {
            try
            {
                var doc = new JournalDocument
                {
                    SchemaVersion = StrictJson.GetString(root, "schemaVersion", required: true),
                    JournalId = StrictJson.GetString(root, "journalId", required: true),
                    PlanId = StrictJson.GetString(root, "planId", required: true),
                    CreatedUtc = StrictJson.GetString(root, "createdUtc", required: true),
                    ToolVersion = StrictJson.GetString(root, "toolVersion", required: true),
                    RuleVersion = StrictJson.GetString(root, "ruleVersion", required: true),
                    MachineName = StrictJson.GetString(root, "machineName", required: true),
                    UserSid = StrictJson.GetString(root, "userSid", required: true),
                    OsVersion = StrictJson.GetString(root, "osVersion", required: true),
                    OsBuild = StrictJson.GetInt(root, "osBuild", required: true),
                    Status = ParseEnum<JournalStatus>(StrictJson.GetString(root, "status", required: true), "status"),
                    IntegritySha256 = StrictJson.GetString(root, "integritySha256", required: true)
                };

                var pvObj = StrictJson.GetObject(root, "productVersions");
                if (pvObj != null)
                {
                    foreach (var kv in pvObj)
                    {
                        doc.ProductVersions[kv.Key] = kv.Value == null ? string.Empty : kv.Value.ToString();
                    }
                }

                var entriesArr = StrictJson.GetArray(root, "entries", required: true);
                foreach (object item in entriesArr)
                {
                    var eo = item as Dictionary<string, object>;
                    if (eo == null) throw new JournalValidationException("日志条目不是 JSON 对象。");
                    var entry = new JournalEntry
                    {
                        Sequence = StrictJson.GetInt(eo, "sequence", required: true),
                        OperationId = StrictJson.GetString(eo, "operationId", required: true),
                        RouteId = StrictJson.GetString(eo, "routeId"),
                        ProductId = StrictJson.GetString(eo, "productId", required: true),
                        GroupId = StrictJson.GetString(eo, "groupId"),
                        Extension = StrictJson.GetString(eo, "extension", required: true),
                        ProgId = StrictJson.GetString(eo, "progId", required: true),
                        Action = StrictJson.GetString(eo, "action", required: true),
                        Hive = ParseEnum<RegistryHiveKind>(StrictJson.GetString(eo, "hive", required: true), "hive"),
                        View = ParseEnum<RegistryViewKind>(StrictJson.GetString(eo, "view", required: true), "view"),
                        SubKeyPath = StrictJson.GetString(eo, "subKeyPath", required: true),
                        ValueName = StrictJson.GetString(eo, "valueName") ?? string.Empty,
                        Preimage = ImageFromDict(StrictJson.GetObject(eo, "preimage", required: true)),
                        ExpectedPostimage = ImageFromDict(StrictJson.GetObject(eo, "expectedPostimage", required: true)),
                        State = ParseEnum<JournalEntryState>(StrictJson.GetString(eo, "state", required: true), "state"),
                        ErrorMessage = StrictJson.GetString(eo, "errorMessage"),
                        UpdatedUtc = StrictJson.GetString(eo, "updatedUtc")
                    };
                    doc.Entries.Add(entry);
                }

                return doc;
            }
            catch (JournalValidationException)
            {
                throw;
            }
            catch (Exception ex)
            {
                throw new JournalValidationException("事务日志字段反序列化失败: " + ex.Message, ex);
            }
        }

        private static RegistryStateImage ImageFromDict(Dictionary<string, object> obj)
        {
            string b64 = StrictJson.GetString(obj, "rawBytesBase64");
            if (!string.IsNullOrEmpty(b64))
            {
                // Validate Base64 eagerly so corrupt base64 fails closed
                Convert.FromBase64String(b64);
            }
            return new RegistryStateImage
            {
                KeyExists = StrictJson.GetBool(obj, "keyExists", required: true),
                ValueExists = StrictJson.GetBool(obj, "valueExists", required: true),
                Kind = ParseEnum<RegistryValueKindEx>(StrictJson.GetString(obj, "kind", required: true), "kind"),
                RawBytesBase64 = b64
            };
        }

        private static TEnum ParseEnum<TEnum>(string value, string fieldName) where TEnum : struct
        {
            if (!Enum.TryParse(value, ignoreCase: false, out TEnum parsed))
            {
                throw new JournalValidationException("无效的枚举值 '" + value + "'（字段 " + fieldName + "）。");
            }
            return parsed;
        }
    }
}
