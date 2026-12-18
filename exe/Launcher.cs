// Launcher.exe - avvia launcher.py con Python senza la finestra nera del prompt.
// Compilare con compila_exe.bat (usa il compilatore C# di Windows, non serve installare nulla).
using System;
using System.Diagnostics;
using System.IO;
using System.Reflection;
using System.Windows.Forms;

[assembly: AssemblyTitle("Launcher modelli locali")]
[assembly: AssemblyProduct("Launcher modelli locali")]
[assembly: AssemblyDescription("Avvia il launcher dei modelli locali, N43 e gli altri programmi")]
[assembly: AssemblyVersion("1.0.0.0")]
[assembly: AssemblyFileVersion("1.0.0.0")]

static class Programma
{
    const string Titolo = "Launcher modelli locali";

    [STAThread]
    static int Main()
    {
        string cartella = AppDomain.CurrentDomain.BaseDirectory;
        string script = Path.Combine(cartella, "launcher.py");
        if (!File.Exists(script))
        {
            MessageBox.Show("Non trovo launcher.py.\n\nLauncher.exe deve stare nella stessa cartella di launcher.py:\n"
                            + cartella, Titolo, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }

        string python = TrovaPython(cartella);
        if (python == null)
        {
            MessageBox.Show("Non trovo Python (pythonw.exe).\n\nSe e' installato in un percorso particolare, scrivilo "
                            + "nel file launcher_python.txt accanto a Launcher.exe.", Titolo,
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }

        string log = Path.Combine(cartella, "launcher_errori.log");
        Process p;
        try
        {
            ProcessStartInfo psi = new ProcessStartInfo(python, "\"" + script + "\"");
            psi.WorkingDirectory = cartella;
            psi.UseShellExecute = false;
            p = Process.Start(psi);
        }
        catch (Exception e)
        {
            MessageBox.Show("Impossibile avviare Python:\n" + e.Message, Titolo, MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }

        // se il launcher si chiude subito con un errore lo mostro, altrimenti lo lascio lavorare
        if (p.WaitForExit(8000) && p.ExitCode != 0)
        {
            string dettaglio = "";
            try
            {
                if (File.Exists(log))
                {
                    string testo = File.ReadAllText(log);
                    dettaglio = testo.Length > 1500 ? testo.Substring(testo.Length - 1500) : testo;
                }
            }
            catch (Exception) { }
            MessageBox.Show("Il launcher si e' chiuso con un errore (codice " + p.ExitCode + ").\n\n" + dettaglio
                            + "\n\nIl dettaglio completo e' in:\n" + log, Titolo,
                            MessageBoxButtons.OK, MessageBoxIcon.Error);
            return 1;
        }
        return 0;
    }

    static string TrovaPython(string cartella)
    {
        // 1) percorso scelto dall'utente
        string scelta = Path.Combine(cartella, "launcher_python.txt");
        if (File.Exists(scelta))
        {
            string p = File.ReadAllText(scelta).Trim().Trim('"');
            if (File.Exists(p))
                return p;
        }
        // 2) il Python con cui e' sempre stato usato il launcher
        string[] noti = { @"C:\Python315\pythonw.exe" };
        foreach (string p in noti)
            if (File.Exists(p))
                return p;
        // 3) il primo pythonw.exe nel PATH
        string path = Environment.GetEnvironmentVariable("PATH") ?? "";
        foreach (string d in path.Split(';'))
        {
            try
            {
                string p = Path.Combine(d.Trim().Trim('"'), "pythonw.exe");
                if (d.Trim().Length > 0 && File.Exists(p))
                    return p;
            }
            catch (Exception) { }
        }
        return null;
    }
}
