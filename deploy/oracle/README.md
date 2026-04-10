# Oracle Always Free 배포 가이드

이 폴더는 아래 2개 앱을 Oracle Linux/Ubuntu VM에 24시간 실행하기 위한 배포용 파일 모음입니다.

- `news_alerts_app.py`: 뉴스 레이더
- `content_brief_studio.py`: 브리프 기반 AI 프롬프트 생성기

## 추천 구조

- 뉴스 레이더: `127.0.0.1:8000`
- 콘텐츠 생성기: `127.0.0.1:8010`
- 외부 공개: `nginx` reverse proxy
- 장기 실행: `systemd`

## 1. VM 준비

Oracle Always Free VM 생성 후 SSH 접속:

```bash
ssh ubuntu@YOUR_SERVER_IP
```

패키지 설치:

```bash
sudo apt update
sudo apt install -y python3 python3-venv python3-pip git nginx
```

## 2. 프로젝트 업로드

가장 쉬운 방식은 Git 사용입니다.

```bash
cd /opt
sudo git clone YOUR_REPO_URL news-radar
sudo chown -R $USER:$USER /opt/news-radar
cd /opt/news-radar
```

Git 없이 파일만 옮길 경우에는 현재 로컬 폴더 내용을 `/opt/news-radar`에 그대로 복사하면 됩니다.

## 3. 가상환경과 패키지 설치

```bash
cd /opt/news-radar
python3 -m venv .venv
source .venv/bin/activate
pip install --upgrade pip
pip install -r news_aggregator/requirements.txt
```

## 4. 런타임 디렉터리 준비

```bash
mkdir -p /opt/news-radar/output/brief_notes
mkdir -p /opt/news-radar/output/content_studio_drafts
sudo mkdir -p /etc/news-radar
```

## 5. 환경변수 파일 만들기

예시 파일을 복사해서 실제 값으로 수정하세요.

```bash
sudo cp deploy/oracle/news-radar.env.example /etc/news-radar/news-radar.env
sudo cp deploy/oracle/content-studio.env.example /etc/news-radar/content-studio.env
sudo nano /etc/news-radar/news-radar.env
sudo nano /etc/news-radar/content-studio.env
```

중요:

- Papago를 쓰지 않을 거면 `NEWS_TRANSLATION_MODE=off`
- 텔레그램 알림을 쓸 거면 `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID` 입력
- 외부 AI 프롬프트 생성기만 쓸 거면 콘텐츠 생성기 쪽은 별도 API 키가 필요 없습니다

## 6. systemd 서비스 등록

서비스 파일 복사:

```bash
sudo cp deploy/oracle/news-radar.service /etc/systemd/system/news-radar.service
sudo cp deploy/oracle/content-studio.service /etc/systemd/system/content-studio.service
```

`WorkingDirectory`와 `ExecStart`가 `/opt/news-radar` 기준이므로, 다른 경로에 올렸다면 서비스 파일도 같이 수정하세요.

또한 Oracle 이미지에 따라 기본 사용자가 다를 수 있습니다.

- Ubuntu 이미지: 보통 `ubuntu`
- Oracle Linux 이미지: 보통 `opc`

따라서 서비스 파일의 `User=`도 실제 사용자명에 맞게 바꿔주세요.

적용 및 시작:

```bash
sudo systemctl daemon-reload
sudo systemctl enable news-radar
sudo systemctl enable content-studio
sudo systemctl start news-radar
sudo systemctl start content-studio
```

상태 확인:

```bash
sudo systemctl status news-radar
sudo systemctl status content-studio
```

로그 확인:

```bash
journalctl -u news-radar -f
journalctl -u content-studio -f
```

## 7. nginx 연결

기본 예시는 `news.example.com`, `studio.example.com` 2개 서브도메인 기준입니다.

```bash
sudo cp deploy/oracle/news-radar.nginx.conf /etc/nginx/sites-available/news-radar
sudo ln -s /etc/nginx/sites-available/news-radar /etc/nginx/sites-enabled/news-radar
sudo nginx -t
sudo systemctl reload nginx
```

도메인이 없으면 테스트용으로는 아래처럼 직접 포트를 열어 접속해도 됩니다.

- 뉴스 레이더: `http://SERVER_IP:8000`
- 콘텐츠 생성기: `http://SERVER_IP:8010`

단, 운영용으로는 nginx + HTTPS 구성을 추천합니다.

## 8. 방화벽

Ubuntu UFW를 쓴다면:

```bash
sudo ufw allow OpenSSH
sudo ufw allow 'Nginx Full'
sudo ufw enable
```

직접 포트를 공개할 경우:

```bash
sudo ufw allow 8000/tcp
sudo ufw allow 8010/tcp
```

## 9. 자주 쓰는 명령

재시작:

```bash
sudo systemctl restart news-radar
sudo systemctl restart content-studio
```

중지:

```bash
sudo systemctl stop news-radar
sudo systemctl stop content-studio
```

환경변수 수정 후 재시작:

```bash
sudo systemctl restart news-radar
sudo systemctl restart content-studio
```

## 운영 팁

- SQLite 파일인 `news_alerts_v3.db`는 `/opt/news-radar` 안에 저장됩니다.
- 장기 운영 시 주기적으로 백업하는 게 좋습니다.
- 이미 대화에 노출된 `Papago`/`Telegram` 토큰은 배포 전에 재발급하는 것을 강하게 권장합니다.
