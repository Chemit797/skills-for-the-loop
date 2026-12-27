# 在空白副本复跑

没有 Python 时用[手工路径](try.md)。以下命令只处理本例的合成文件，不执行目录里的 SQL 或页面脚本。

两份留存页含 Lucide 图标。单独复制或转交时请保留[许可与来源说明](../../../../NOTICE.md)所列的许可文本。

## 先准备目录

在一个获准的空白演练目录下准备下列内容。用同一个 PowerShell 会话从这个目录顺序执行。Python 3.11 以上，仅需标准库。

- `bundle/` 放交付副本，保留 `examples/phase4/trace/`、`examples/phase4/board/`、`tools/phase4/check_scope.py` 和 `tools/source_diff.py` 的相对位置。[工具说明](../../../tools/phase4/README.md)给出了清单格式与边界。
- **不备生成器也能比。** 此时下文对读随附的两张留存页，无法据此声称自己生成了页面。
- **需要实际构建时**，另备受信任的 `studio/` 副本，与 `bundle/` 同级。按[实测记录](observed.json)的 `dependencies` 核版。十件为 `work.py`、`folder_board.py`、`工作区规则.toml` 和 `src/` 下的 `shell.html`、`style.css`、`icons.json`、`app.js`、`rules.js`、`actions.js`、`live.js`。初始化还复制 `workflow/`、`skills/` 和 `.agents/`。本例只在生成器副本内准备 `workflow/共享录入.md`（一句演练说明）、空的 `skills/`、`.agents/skills/`。别带入其他项目文档。

## 一　复制首件

命令把新项目放到 `workspace/`。已有目录不初始化，另选空白演练目录。两名成员短名仅供本例初始化。生成器与核对器的 Python 启动参数不同。

~~~powershell
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
$base = (Get-Item -LiteralPath .).FullName
$sample = Join-Path $base 'bundle/examples/phase4'
$trace = Join-Path $sample 'trace/project'
$board = Join-Path $sample 'board'
$work = Join-Path $base 'workspace'
$check = Join-Path $base 'bundle/tools/phase4/check_scope.py'
$build = Test-Path -LiteralPath './studio/work.py' -PathType Leaf
if (Test-Path -LiteralPath $work) { throw '请换空白演练目录' }
if ($build) {
    python -E -S -B -X utf8 studio/work.py init workspace --name 青石书库 --members audit desk
    Write-Output "init $LASTEXITCODE"
    if ($LASTEXITCODE -ne 0) { throw '初始化未完成' }
} else {
    New-Item -ItemType Directory -Path $work | Out-Null
}

function Add-QingshiFile([string]$From, [string]$Name) {
    $out = Join-Path $work $Name
    [System.IO.Directory]::CreateDirectory([System.IO.Path]::GetDirectoryName($out)) | Out-Null
    [System.IO.File]::Copy((Join-Path $From $Name), $out, $false)
}
function Show-QingshiStage([string]$List, [string]$Page) {
    Push-Location -LiteralPath $work
    try {
        python -I -B -X utf8 $check board $List $Page
        Write-Output "board $LASTEXITCODE"
        python -I -B -X utf8 $check files files.json
        Write-Output "files $LASTEXITCODE"
    } finally { Pop-Location }
}
function New-QingshiView {
    python -E -S -B -X utf8 studio/work.py build workspace
    Write-Output "build $LASTEXITCODE"
    if ($LASTEXITCODE -ne 0) { throw '先核构建诊断' }
}

$first = @(
    'files.json', 'data/D14.md', 'data/附件/catalog.md', 'data/附件/east/routes.csv',
    'code/C14.md', 'code/附件/job.json', 'code/附件/r2/route.sql',
    'logs/L14.md', 'logs/附件/run.json', 'evaluation/E14.md',
    'evaluation/附件/archive.json', 'memory/M14.md'
)
foreach ($name in $first) { Add-QingshiFile $trace $name }
Add-QingshiFile $board 'records-first.json'
Add-QingshiFile $board 'records-now.json'
$old = 'first.html.txt'
if ($build) {
    New-QingshiView
    [System.IO.File]::Copy((Join-Path $work 'index.html'), (Join-Path $work $old), $false)
} else {
    Add-QingshiFile (Join-Path $board 'views') $old
}
Show-QingshiStage records-first.json $old
~~~

初版 5 条记录可核，清单第 4 件缺失。此处 `board` 预期退出 0，`files` 预期退出 1。缺件不能记作摘要冲突。

## 二　只补文件

~~~powershell
$arrival = Join-Path $board 'arrival'
Add-QingshiFile $arrival 'evaluation/附件/report.csv'
Add-QingshiFile $arrival 'logs/附件/return.md'
$page = $old
if ($build) {
    New-QingshiView
    $page = 'index.html'
}
Show-QingshiStage records-first.json $page
~~~

对照 F15、报表与原清单。预期 4 件实比相符，记录仍为 5 条。有生成器时还可比较当前 `index.html` 和旧页的 `board-version`。留存页不包含随件报表本身。

## 三　先订正，暂不重建

~~~powershell
$amend = Join-Path $board 'amend'
Add-QingshiFile $amend 'logs/L15.md'
Add-QingshiFile $amend 'memory/M15.md'
Show-QingshiStage records-now.json $page
~~~

此时 `board` 预期退出 1。按新清单应收 7 条，旧页只收 5 条。两条 `unlisted` 不能单凭页面判为被剔除。

## 四　重建或查新版留存页

~~~powershell
if ($build) {
    New-QingshiView
    $page = 'index.html'
} else {
    $page = 'rebuilt.html.txt'
    Add-QingshiFile (Join-Path $board 'views') $page
}
Show-QingshiStage records-now.json $page
~~~

预期 `board` 和 `files` 均退出 0。原页仍在 `workspace/first.html.txt`。重新初始化会分配新项目号，页面生成时间也会变。比较本轮的记录内容、引用与状态，不要求全页摘要等于另一次初始化。

[看分项实测、换目录与恢复范围](checks.md)
