using System;
using System.Collections.Generic;
using AppAssocGuard.Core.Abstractions;
using AppAssocGuard.Core.Models;

namespace AppAssocGuard.Core.Discovery
{
    public static class RegistryReadHelper
    {
        public static List<PhysicalAdvertisement> ReadAdvertisementBothViews(
            IRegistryStore registry,
            RegistryHiveKind hive,
            string subKeyPath,
            string valueName,
            AdvertisementSlotKind slotKind)
        {
            var result = new List<PhysicalAdvertisement>();
            RegistryValueSnapshot snap64 = registry.ReadValue(hive, RegistryViewKind.Registry64, subKeyPath, valueName);
            RegistryValueSnapshot snap32 = registry.ReadValue(hive, RegistryViewKind.Registry32, subKeyPath, valueName);

            bool has64 = snap64 != null && snap64.KeyExists && snap64.ValueExists;
            bool has32 = snap32 != null && snap32.KeyExists && snap32.ValueExists;

            if (has64 && has32)
            {
                if (snap64.ByteEquals(snap32))
                {
                    result.Add(new PhysicalAdvertisement
                    {
                        SlotKind = slotKind,
                        Snapshot = snap64,
                        SharedAcrossViews = true
                    });
                }
                else
                {
                    // Distinct redirected values in 64-bit vs 32-bit view: keep both!
                    result.Add(new PhysicalAdvertisement
                    {
                        SlotKind = slotKind,
                        Snapshot = snap64,
                        SharedAcrossViews = false
                    });
                    result.Add(new PhysicalAdvertisement
                    {
                        SlotKind = slotKind,
                        Snapshot = snap32,
                        SharedAcrossViews = false
                    });
                }
            }
            else if (has64)
            {
                result.Add(new PhysicalAdvertisement
                {
                    SlotKind = slotKind,
                    Snapshot = snap64,
                    SharedAcrossViews = false
                });
            }
            else if (has32)
            {
                result.Add(new PhysicalAdvertisement
                {
                    SlotKind = slotKind,
                    Snapshot = snap32,
                    SharedAcrossViews = false
                });
            }

            return result;
        }

        public static RegistryValueSnapshot ReadFirstExistingValue(
            IRegistryStore registry,
            RegistryHiveKind hive,
            string subKeyPath,
            string valueName)
        {
            RegistryValueSnapshot s64 = registry.ReadValue(hive, RegistryViewKind.Registry64, subKeyPath, valueName);
            if (s64 != null && s64.KeyExists && s64.ValueExists) return s64;
            RegistryValueSnapshot s32 = registry.ReadValue(hive, RegistryViewKind.Registry32, subKeyPath, valueName);
            if (s32 != null && s32.KeyExists && s32.ValueExists) return s32;
            return s64 ?? s32;
        }

        public static List<string> GetMergedValueNames(IRegistryStore registry, RegistryHiveKind hive, string subKeyPath)
        {
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var list = new List<string>();
            AddUnique(registry.GetValueNames(hive, RegistryViewKind.Registry64, subKeyPath), seen, list);
            AddUnique(registry.GetValueNames(hive, RegistryViewKind.Registry32, subKeyPath), seen, list);
            return list;
        }

        public static List<string> GetMergedSubKeyNames(IRegistryStore registry, RegistryHiveKind hive, string subKeyPath)
        {
            var seen = new HashSet<string>(StringComparer.OrdinalIgnoreCase);
            var list = new List<string>();
            AddUnique(registry.GetSubKeyNames(hive, RegistryViewKind.Registry64, subKeyPath), seen, list);
            AddUnique(registry.GetSubKeyNames(hive, RegistryViewKind.Registry32, subKeyPath), seen, list);
            return list;
        }

        public static bool KeyExistsAnyView(IRegistryStore registry, RegistryHiveKind hive, string subKeyPath)
        {
            return registry.KeyExists(hive, RegistryViewKind.Registry64, subKeyPath) ||
                   registry.KeyExists(hive, RegistryViewKind.Registry32, subKeyPath);
        }

        private static void AddUnique(string[] names, HashSet<string> seen, List<string> list)
        {
            if (names == null) return;
            foreach (string n in names)
            {
                if (n != null && seen.Add(n))
                {
                    list.Add(n);
                }
            }
        }
    }
}
