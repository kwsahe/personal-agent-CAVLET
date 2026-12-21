# UI Automation 시험용 창. 초점을 빼앗지 않고 화면 구석에 뜬다. 입력이 닫히면 스스로 사라진다.
Add-Type -ReferencedAssemblies System.Windows.Forms, System.Drawing -TypeDefinition @'
using System; using System.Drawing; using System.Windows.Forms; using System.Threading;
public class Probe : Form {
  int n; Label count = new Label { Text = "0", AccessibleName = "count", Location = new Point(200, 40), AutoSize = true };
  protected override bool ShowWithoutActivation { get { return true; } }
  public Probe() {
    Text = "CAVLET probe"; StartPosition = FormStartPosition.Manual; Location = new Point(20, 20); Size = new Size(460, 420); ShowInTaskbar = false;
    var menu = new MenuStrip(); var file = new ToolStripMenuItem("파일"); file.DropDownItems.Add("새로 만들기"); file.DropDownItems.Add("저장"); menu.Items.Add(file); Controls.Add(menu);
    var plus = new Button { Text = "더하기", Location = new Point(20, 35) }; plus.Click += (s, e) => { n++; count.Text = "count " + n; Text = "CAVLET probe " + n; }; Controls.Add(plus);
    Controls.Add(new Button { Text = "꺼진 단추", Enabled = false, Location = new Point(110, 35) }); Controls.Add(count);
    Controls.Add(new TextBox { AccessibleName = "본문", Multiline = true, Location = new Point(20, 70), Size = new Size(380, 90), Text = "첫 줄" });
    Controls.Add(new TextBox { AccessibleName = "비밀번호", UseSystemPasswordChar = true, Location = new Point(20, 170), Width = 180, Text = "hunter2-secret" });
    Controls.Add(new TextBox { AccessibleName = "API 키", Location = new Point(220, 170), Width = 180, Text = "sk-visible-but-secret" });
    Controls.Add(new CheckBox { Text = "자동 줄 바꿈", Location = new Point(20, 200), AutoSize = true });
    var list = new ListBox { AccessibleName = "목록", Location = new Point(20, 230), Size = new Size(180, 80) }; list.Items.AddRange(new object[] { "사과", "배", "감" }); Controls.Add(list);
    var pop = new Button { Text = "묻기", Location = new Point(220, 230) }; pop.Click += (s, e) => { BeginInvoke((Action)(() => MessageBox.Show(this, "정말 지울까요?", "확인", MessageBoxButtons.YesNo))); }; Controls.Add(pop);
    var slow = new Button { Text = "사라질 단추", Location = new Point(300, 230) }; slow.Click += (s, e) => slow.Visible = false; Controls.Add(slow);
    var area = new Rectangle(220, 270, 80, 25); Controls.Add(new Button { Text = "위 단추", Bounds = area }); Controls.Add(new Button { Text = "깔린 단추", Bounds = area });
    var veil = new Veil(); var cover = new Button { Text = "투명 창", Location = new Point(310, 270) }; cover.Click += (s, e) => { TopMost = true; veil.Visible = !veil.Visible; }; Controls.Add(cover);
    Shown += (s, e) => { Console.WriteLine(Handle.ToInt64()); Console.Out.Flush(); };
    new Thread(() => { Console.In.ReadToEnd(); Environment.Exit(0); }) { IsBackground = true }.Start();
  }
  // LG 그램의 LGDisplayService 처럼 늘 화면을 덮고 있지만 비어 있는 픽셀이라 누르면 그대로 지나가는 창
  class Veil : Form {
    public Veil() { FormBorderStyle = FormBorderStyle.None; ShowInTaskbar = false; StartPosition = FormStartPosition.Manual; Bounds = new Rectangle(0, 0, 520, 480); BackColor = Color.Magenta; TransparencyKey = Color.Magenta; TopMost = true; }
    protected override bool ShowWithoutActivation { get { return true; } }
    protected override CreateParams CreateParams { get { var p = base.CreateParams; p.ExStyle |= 0x08000000 | 0x80; return p; } }
  }
  [STAThread] public static void Go() { Application.EnableVisualStyles(); Application.Run(new Probe()); }
}
'@
[Probe]::Go()
