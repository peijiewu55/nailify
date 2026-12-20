# Nailify 服务器发布

## 组员怎样更新网站

1. 在 GitHub 查看 PR 的文件变更，尤其检查 Python 代码、输入素材和依赖。确认无误后合入 `main`。直接推送到 `main` 的提交也会触发部署。未合并的 PR 和其他分支不会上线。
2. 服务器每轮检查结束约 3 分钟后再次检查。下载、验证和预生成播放器缓存需要额外时间。无需在 Fork 里拉取代码来触发上线，Pull 只是为了更新自己的电脑。
3. 刷新网站，看侧边栏底部的 7 位版本号，和 GitHub 的 `main` 最新提交比对。PR 采用合并提交时，请核对合并后的提交号。新插件会出现在算法页和私人工作台的新建实验页。

**精选实验需要附上真实运行结果。** 如果 PR 只新增算法，不会自动在轻量服务器上跑全帧实验。先按下面的示例在配置好 benchmark 的电脑上替换求解器名并运行。

```sh
python workbench.py all --solver palette --side 0 --frames 86 --animation soft --no-close_loop
```

把命令最后打印的相对路径加到 `data/featured.json`。参照已有的 `.gitignore` 规则仅放行本次实验目录，提交两份 GIF、排列 NPY、run.json 和 metrics.json。按不同编号保存新实验，避免覆盖他人的既有记录。同步对比默认取前五组，内置六图成绩须另行实测后更新 `data/summaries/photo-suite.json`。

## 已部署实例的维护

服务器主动通过 HTTPS 只读拉取公开仓库。更新过程中不需要在 GitHub 保存 SSH 私钥、向公网开放工作台或上传本地未提交的文件。公开站仅展示仓库内的实验。工作台仍通过 SSH 隧道使用。

- `nailify-update.timer` 调用同名的 oneshot 服务。独立的 `nailify-update` 系统用户负责拉取 `main`，裸仓库缓存位于 `/var/cache/nailify-update/repo.git`。只接受快进更新。
- `nailify-build` 在隔离网络和私有数据的临时环境中验证插件接口、16×16 四帧试算、精选排列、页面和公开权限，并生成 CSV 和 PNG 播放缓存。准备失败时继续使用原版本。依赖由管理员单独安装，更新器不会自动执行仓库里的安装脚本。更改依赖时请先通知管理员。
- 有活动任务时延后切换。切换期间暂停提交新任务，并重启两套服务。正在打开的私人工作台表单需刷新，任务中心的内存列表会重置。新版本健康检查失败时尝试切回上一版。
- 公共展示和私人工作台使用 `/opt/nailify/current` 指向的发布目录，分别以不同用户运行。私有数据保存在 `/var/lib/nailify/data`，私有上传插件在 `/var/lib/nailify/uploads`。新版本仅补齐缺失的内置文件、更新两份内置索引并重建汇总 CSV。私有上传与内置插件同名时优先使用仓库版，原上传文件仍保留。
- 主机上实际运行的发布程序与入口来自管理员审核后安装到 `/opt/nailify/admin` 的副本。变更此目录中的脚本或 systemd 单元需要管理员单独安装。普通应用提交不会改写发布程序。现有服务使用独立的 systemd 覆盖配置，展示端设置 `NAILIFY_MODE=gallery` 与 `NAILIFY_HOST`，工作台设置 `NAILIFY_MODE=private` 和 `NAILIFY_STATE=/var/lib/nailify`。两边都保留原有监听地址和访问限制。

在服务器终端检查定时器、发布日志和线上版本可用以下命令。

```sh
systemctl list-timers --all nailify-update.timer
sudo journalctl -u nailify-update.service -n 40 --no-pager
readlink /opt/nailify/current
```

要立即检查一次，可执行 `sudo systemctl start nailify-update.service`。Git 拉取失败时同一轮最多尝试三次，仍失败则等待下一轮。若连续构建失败，先查日志并修正代码或补齐依赖。

若上线后发现问题，可在没有运行中实验时手动回退。先停定时器，等正在进行的更新完成，确认 `previous` 存在再执行回退。回退只切换程序版本，私有实验保持原样。

```sh
sudo systemctl disable --now nailify-update.timer
systemctl status nailify-update.service --no-pager
readlink /opt/nailify/previous
sudo python3 -I /opt/nailify/admin/update.py --rollback
```

在 `main` 修复后，用 `sudo systemctl enable --now nailify-update.timer` 恢复自动更新。发布决策的离线测试在 Linux 仓库根目录运行 `python3 -m unittest -v deploy.test_update`。
