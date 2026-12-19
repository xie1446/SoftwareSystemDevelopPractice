// 历史启动器源码：对应根目录「启动系统.exe」已于 2026-12-19 删除；
// 当前启动方式为根目录「启动Docker部署.bat」/「停止Docker部署.bat」。
using System;
using System.Diagnostics;
using System.IO;
using System.Net.Sockets;
using System.Threading;
using System.Windows.Forms;

namespace ZkSimLauncher
{
    internal static class Program
    {
        [STAThread]
        private static void Main()
        {
            Application.EnableVisualStyles();
            string root = AppDomain.CurrentDomain.BaseDirectory.TrimEnd('\\');
            string python = Path.Combine(root, @".venv\Scripts\python.exe");
            string db = Path.Combine(root, @"data\zk_sim.db");
            string dist = Path.Combine(root, @"frontend\dist\index.html");

            if (!File.Exists(python))
            {
                MessageBox.Show("未找到 .venv\\Scripts\\python.exe。\n请先在项目根目录创建虚拟环境并安装依赖。",
                    "启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            if (!File.Exists(Path.Combine(root, @"backend\app\main.py")))
            {
                MessageBox.Show("未找到 backend\\app\\main.py，请确认 exe 放在项目根目录。",
                    "启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }
            if (!File.Exists(dist))
            {
                MessageBox.Show("未找到 frontend\\dist\\index.html。\n请先在 frontend 目录执行 npm install 和 npm run build。",
                    "启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }

            // 首次运行：库不存在才建库、灌样例，不覆盖已有数据。
            if (!File.Exists(db))
            {
                string output;
                if (!RunHidden(python, "scripts/init_db.py", root, out output) ||
                    !RunHidden(python, "scripts/seed.py", root, out output))
                {
                    MessageBox.Show("初始化数据库失败：\n" + output,
                        "启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
                    return;
                }
            }

            bool backendWasRunning = PortOpen("127.0.0.1", 8000);

            if (!backendWasRunning)
            {
                StartVisible(python,
                    "-m uvicorn app.main:app --app-dir backend --host 127.0.0.1 --port 8000",
                    root);
            }

            bool backendReady = WaitPort("127.0.0.1", 8000, 30000);
            if (!backendReady)
            {
                MessageBox.Show("后端 30 秒内未就绪。\n请查看后端命令行窗口的报错信息。",
                    "启动失败", MessageBoxButtons.OK, MessageBoxIcon.Error);
                return;
            }

            try
            {
                Process.Start(new ProcessStartInfo("http://127.0.0.1:8000/") { UseShellExecute = true });
            }
            catch
            {
                // 浏览器打不开时仍保留服务窗口，不阻断启动。
            }

            string text = "系统已启动：http://127.0.0.1:8000/\n";
            text += "接口文档：http://127.0.0.1:8000/api/docs\n";
            text += "\n前端由后端同源托管，不需要 npm。\n";
            text += "停止服务：关闭后端命令行窗口，或按 Ctrl+C。";
            MessageBox.Show(text, "广州中考录取模拟系统", MessageBoxButtons.OK, MessageBoxIcon.Information);
        }

        private static bool RunHidden(string file, string arguments, string workingDirectory, out string output)
        {
            output = "";
            try
            {
                var psi = new ProcessStartInfo(file, arguments)
                {
                    WorkingDirectory = workingDirectory,
                    UseShellExecute = false,
                    CreateNoWindow = true,
                    RedirectStandardOutput = true,
                    RedirectStandardError = true
                };
                using (Process p = Process.Start(psi))
                {
                    output = p.StandardOutput.ReadToEnd() + p.StandardError.ReadToEnd();
                    p.WaitForExit();
                    return p.ExitCode == 0;
                }
            }
            catch (Exception ex)
            {
                output = ex.Message;
                return false;
            }
        }

        private static void StartVisible(string file, string arguments, string workingDirectory)
        {
            var psi = new ProcessStartInfo(file, arguments)
            {
                WorkingDirectory = workingDirectory,
                UseShellExecute = true
            };
            Process.Start(psi);
        }

        private static bool PortOpen(string host, int port)
        {
            try
            {
                using (var client = new TcpClient())
                {
                    IAsyncResult ar = client.BeginConnect(host, port, null, null);
                    if (!ar.AsyncWaitHandle.WaitOne(300)) return false;
                    client.EndConnect(ar);
                    return true;
                }
            }
            catch
            {
                return false;
            }
        }

        private static bool WaitPort(string host, int port, int timeoutMs)
        {
            int waited = 0;
            while (waited < timeoutMs)
            {
                if (PortOpen(host, port)) return true;
                Thread.Sleep(500);
                waited += 500;
            }
            return PortOpen(host, port);
        }
    }
}