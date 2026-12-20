// 뉴스한컷 데스크톱 앱: 파이썬 UI 서버를 숨겨서 켜고, 그 주소를 앱 창에 연다. 창을 닫으면 서버도 끈다.
const { app, BrowserWindow, shell } = require('electron');
const { spawn, execFileSync } = require('child_process');
const path = require('path');

const fs = require('fs');
process.on('uncaughtException', (e) => { try { fs.writeFileSync(path.join(__dirname, 'error.log'), String(e && e.stack || e)); } catch (_) {} });
const ROOT = path.resolve(__dirname, '..');            // 뉴스한컷 폴더
const SERVER = path.join(ROOT, '코드', 'ui', 'server.py');
const PORT = 8780;                                      // 시작.bat(8770)과 겹치지 않게

let py = null, win = null;

function startServer() {
  return new Promise((resolve, reject) => {
    py = spawn('python', [SERVER, '--no-browser', '--port', String(PORT)], {
      cwd: ROOT,
      windowsHide: true,
      env: { ...process.env, PYTHONUNBUFFERED: '1', PYTHONIOENCODING: 'utf-8' },
    });
    let buf = '', done = false;
    const finish = (fn, v) => { if (!done) { done = true; fn(v); } };
    py.stdout.on('data', (d) => {
      buf += d.toString('utf8');
      const m = buf.match(/http:\/\/127\.0\.0\.1:\d+/);
      if (m) finish(resolve, m[0]);
    });
    py.stderr.on('data', (d) => { buf += d.toString('utf8'); });
    py.on('error', (e) => finish(reject, new Error('python 을 실행하지 못했어요: ' + e.message)));
    py.on('exit', (c) => finish(reject, new Error('서버가 바로 꺼졌어요 (코드 ' + c + ')\n' + buf.slice(-600))));
    setTimeout(() => finish(reject, new Error('서버가 20초 안에 켜지지 않았어요.\n' + buf.slice(-600))), 20000);
  });
}

function stopServer() {
  if (!py || py.killed) return;
  // 윈도우: 서버가 띄운 하위 프로세스(렌더 등)까지 같이 끈다
  // 앱이 먼저 끝나 버려 종료 명령이 안 도는 일이 없도록 끝날 때까지 기다린다 (동기)
  try { execFileSync('taskkill', ['/pid', String(py.pid), '/T', '/F'], { stdio: 'ignore', windowsHide: true, timeout: 5000 }); } catch (_) {}
  py = null;
}

async function createWindow() {
  win = new BrowserWindow({
    width: 1480, height: 940, minWidth: 1100, minHeight: 700,
    title: '뉴스한컷', backgroundColor: '#000000', autoHideMenuBar: true,
    webPreferences: { contextIsolation: true, nodeIntegration: false },
  });
  win.setMenuBarVisibility(false);
  // 바깥 주소(유튜브 등)는 기본 브라우저로
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (!url.startsWith('http://127.0.0.1')) { shell.openExternal(url); return { action: 'deny' }; }
    return { action: 'allow' };
  });
  try {
    const url = await startServer();
    await win.loadURL(url);
  } catch (e) {
    await win.loadURL('data:text/html;charset=utf-8,' + encodeURIComponent(
      '<body style="background:#000;color:#fff;font:16px sans-serif;padding:40px"><h2 style="color:#ffe14d">UI 를 켜지 못했어요</h2><pre style="white-space:pre-wrap;color:#bdbdbd">' +
      String(e.message).replace(/</g, '&lt;') + '</pre></body>'));
  }
}

app.whenReady().then(createWindow);
app.on('window-all-closed', () => { stopServer(); app.quit(); });
app.on('before-quit', stopServer);
