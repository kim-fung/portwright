using System;
using System.Runtime.InteropServices;
using System.Windows.Forms;

static class Program
{
    [STAThread]
    static void Main()
    {
        MessageBox.Show("This app is running as " + RuntimeInformation.ProcessArchitecture, "MyApp");
    }
}
