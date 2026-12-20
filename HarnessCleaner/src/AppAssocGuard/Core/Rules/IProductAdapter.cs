using System.Collections.Generic;
using AppAssocGuard.Core.Abstractions;
using AppAssocGuard.Core.Models;

namespace AppAssocGuard.Core.Rules
{
    public sealed class AdapterScanResult
    {
        public ProductInstallInfo InstallInfo { get; set; }
        public WorkBuddyMarkerInfo WorkBuddyMarker { get; set; }
        public List<AssociationRoute> Routes { get; set; } = new List<AssociationRoute>();
        public List<DiagnosticFinding> Findings { get; set; } = new List<DiagnosticFinding>();
        public List<string> Warnings { get; set; } = new List<string>();
    }

    public interface IProductAdapter
    {
        string ProductId { get; }
        string DisplayName { get; }
        string[] TargetProcessNames { get; }
        AdapterScanResult Scan(IRegistryStore registry, IFileSystem fs, IEnvironmentContext env);
        bool IsProgIdOwnedByProduct(string progId, ProductInstallInfo installInfo);
        bool IsExecutableOwnedByProduct(string executablePath, ProductInstallInfo installInfo);
    }
}
