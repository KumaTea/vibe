using AppAssocGuard.Core.Execution;
using AppAssocGuard.Core.Json;
using AppAssocGuard.Core.Models;
using AppAssocGuard.Tests.Fixtures;
using Xunit;

namespace AppAssocGuard.Tests
{
    public sealed class UpdateControlServiceTests
    {
        [Fact]
        public void WorkBuddyUpdateControl_DisableAndRestore_PreservesOtherConfigKeysAndBackup()
        {
            var fx = new GoldenR1R2Fixture();
            fx.Registry.SeedKey(RegistryHiveKind.CurrentUser, "Environment");
            string cfgPath = fx.Env.UserProfilePath + @"\.workbuddy\app\app-config.json";
            fx.FileSystem.SeedFile(cfgPath, "{ \"theme\": \"dark\", \"startupForceAutoUpdate\": true }");

            var svc = new UpdateControlService(fx.Registry, fx.FileSystem, fx.ShellNotifier, fx.Env);

            UpdateControlStatus s0 = svc.InspectStatus();
            Assert.Equal(UpdateBlockState.DefaultEnabled, s0.WorkBuddyState);

            svc.DisableWorkBuddyAutoUpdate();
            UpdateControlStatus s1 = svc.InspectStatus();
            Assert.Equal(UpdateBlockState.Disabled, s1.WorkBuddyState);
            Assert.Equal(UpdateControlService.WorkBuddyBlockedUrl, s1.WorkBuddyEnvValue);
            Assert.Equal(false, s1.WorkBuddyStartupForceAutoUpdate);
            Assert.True(fx.FileSystem.FileExists(cfgPath + ".harnesscleaner.bak"));
            Assert.Equal(1, fx.ShellNotifier.EnvNotifyCount);

            // Other JSON keys preserved
            var parsedAfterDisable = StrictJson.ParseObject(fx.FileSystem.ReadAllText(cfgPath));
            Assert.Equal("dark", StrictJson.GetString(parsedAfterDisable, "theme"));

            svc.RestoreWorkBuddyAutoUpdate();
            UpdateControlStatus s2 = svc.InspectStatus();
            Assert.Equal(UpdateBlockState.DefaultEnabled, s2.WorkBuddyState);
            Assert.Null(s2.WorkBuddyEnvValue);
            Assert.Null(s2.WorkBuddyStartupForceAutoUpdate);
            Assert.Equal(2, fx.ShellNotifier.EnvNotifyCount);

            var parsedAfterRestore = StrictJson.ParseObject(fx.FileSystem.ReadAllText(cfgPath));
            Assert.Equal("dark", StrictJson.GetString(parsedAfterRestore, "theme"));
        }

        [Fact]
        public void DoubaoUpdateControl_DisableAndRestore_TogglesVulcanEnvVar()
        {
            var fx = new GoldenR1R2Fixture();
            fx.Registry.SeedKey(RegistryHiveKind.CurrentUser, "Environment");
            var svc = new UpdateControlService(fx.Registry, fx.FileSystem, fx.ShellNotifier, fx.Env);

            Assert.Equal(UpdateBlockState.DefaultEnabled, svc.InspectStatus().DoubaoState);

            svc.DisableDoubaoAutoUpdate();
            var disabled = svc.InspectStatus();
            Assert.Equal(UpdateBlockState.Disabled, disabled.DoubaoState);
            Assert.Equal("1", disabled.DoubaoEnvValue);
            Assert.Equal(1, fx.ShellNotifier.EnvNotifyCount);

            svc.RestoreDoubaoAutoUpdate();
            var restored = svc.InspectStatus();
            Assert.Equal(UpdateBlockState.DefaultEnabled, restored.DoubaoState);
            Assert.Null(restored.DoubaoEnvValue);
            Assert.Equal(2, fx.ShellNotifier.EnvNotifyCount);
        }
    }
}
