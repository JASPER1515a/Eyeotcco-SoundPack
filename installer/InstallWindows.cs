using System;
using System.IO;
using System.Security.Cryptography;
using System.Windows.Forms;

internal static class InstallWindows
{
    private const string Bank = "Eopneunbyeol.dls";

    private static bool MatchesPackage(string path)
    {
        using (var file = File.OpenRead(path))
        using (var sha = SHA256.Create())
        {
            string actual = BitConverter.ToString(sha.ComputeHash(file)).Replace("-", "");
            return actual.Equals(PackRelease.Hash, StringComparison.OrdinalIgnoreCase);
        }
    }

    private static void Install(string source, string destination)
    {
        string directory = Path.GetDirectoryName(destination);
        Directory.CreateDirectory(directory);
        string temporary = Path.Combine(directory, Guid.NewGuid().ToString("N") + ".tmp");
        try
        {
            File.Copy(source, temporary);
            if (!MatchesPackage(temporary))
                throw new InvalidDataException("사운드팩 파일의 SHA-256 값이 배포본과 다릅니다. ZIP을 다시 받아 주세요.");
            if (File.Exists(destination) && MatchesPackage(destination)) return;
            try
            {
                File.Move(temporary, destination);
            }
            catch (IOException)
            {
                if (!File.Exists(destination)) throw;
                File.Replace(temporary, destination, null);
            }
        }
        finally
        {
            if (File.Exists(temporary)) File.Delete(temporary);
        }
    }

    [STAThread]
    private static int Main(string[] args)
    {
        bool quiet = args.Length == 1 && args[0] == "--quiet";
        if (args.Length != 0 && !quiet) return 2;
        string title = "없는별 사운드팩 " + PackRelease.Version;
        try
        {
            string local = Environment.GetEnvironmentVariable("LOCALAPPDATA");
            if (String.IsNullOrEmpty(local) || !Path.IsPathRooted(local))
                throw new IOException("Windows 사용자 데이터 폴더를 찾을 수 없습니다.");
            string target = Path.Combine(local, "Eyeotcco", "SoundPacks", "Eopneunbyeol", Bank);
            string source = Path.Combine(AppDomain.CurrentDomain.BaseDirectory, "soundpack", Bank);
            Install(source, target);
            if (!quiet)
                MessageBox.Show("설치가 완료되었습니다.\n\n" + target
                    + "\n\n이엇꼬 1.5.2에서는 README의 순서대로 이 파일을 음원으로 지정하고 다시 실행해 주세요.",
                    title, MessageBoxButtons.OK, MessageBoxIcon.Information);
            return 0;
        }
        catch (Exception ex)
        {
            if (!quiet)
                MessageBox.Show("사운드팩을 설치하지 못했습니다.\n\n" + ex.Message,
                    title, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
    }
}
