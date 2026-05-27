
import sys
import time as time_module
from datetime import datetime, timedelta, time
from playwright.sync_api import sync_playwright

# ================= 配置区 =================
TARGET_URL = "https://www.cls.cn/telegraph"


class ClsSyncSpider:
    def __init__(self):
        self.target_dt = self._get_trading_boundary()
        self.results = []
        self.seen_ids = set()

    def _get_trading_boundary(self) -> datetime:
        """根据需求计算上个交易日 15:00:00 的绝对时间"""
        now = datetime.now()
        wd = now.weekday()  # 0=周一, 6=周日
        
        # 周一运行回溯至上周五(3天前)；周日/周六回溯至周五；其他工作日回溯至昨天
        if wd == 0:
            offset = 3
        elif wd == 6:
            offset = 2
        elif wd == 5:
            offset = 1
        else:
            offset = 1
        
        target_date = now.date() - timedelta(days=offset)
        # 排除周末非交易日
        while target_date.weekday() >= 5:
            target_date -= timedelta(days=1)
            
        boundary = datetime.combine(target_date, time(15, 0, 0))
        print(f"[*] 当前系统时间: {now.strftime('%Y-%m-%d %H:%M:%S')}")
        print(f"[*] 起始判定边界 (上个交易日15:00): {boundary.strftime('%Y-%m-%d %H:%M:%S')}")
        return boundary

    def scrape(self):
        with sync_playwright() as p:
            print("[*] 正在启动 Chromium 浏览器...")
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(
                viewport={'width': 1280, 'height': 800},
                user_agent="Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36",
                locale="zh-CN"
            )
            page = context.new_page()
            
            print(f"[*] 正在加载页面: {TARGET_URL}")
            page.goto(TARGET_URL, wait_until="commit", timeout=60000)
            
            # 1. 切换“加红”分类
            print("[*] 正在尝试切换‘加红’频道...")
            try:
                red_btn = page.get_by_text("加红").first
                red_btn.wait_for(state="visible", timeout=15000)
                red_btn.click()
                print("[+] 成功切换‘加红’频道")
                time_module.sleep(3) # 等待网络请求加载完成
            except Exception as e:
                print(f"[!] 切换频道失败 ({e})，将在当前页面直接进行采集")

            finished = False
            round_count = 1
            
            while not finished and round_count <= 40:
                # 2. 调用浏览器 JS 提取 DOM
                # 通过 .telegraph-content-box 锚定，利用 nextElementSibling 获取正文，完全免疫 class 混淆
                items_data = page.evaluate('''
                    () => {
                        const news = [];
                        const boxes = document.querySelectorAll('.telegraph-content-box');
                        
                        boxes.forEach(box => {
                            const tEl = box.querySelector('.telegraph-time-box');
                            if (tEl) {
                                // 核心改良：时间 span 的下一个相邻兄弟节点必定是正文容器
                                const cEl = tEl.nextElementSibling;
                                
                                // 寻找当前条目最外层容器，获取其下的详情页链接
                                const parentItem = box.closest('div[class*="b-b-w-1"]') || box.parentElement.parentElement;
                                const aEl = parentItem ? parentItem.querySelector('a[href^="/detail/"]') : null;
                                
                                if (cEl) {
                                    const clone = cEl.cloneNode(true);
                                    // 移除“展开/收起”按钮干扰字符
                                    const toggles = clone.querySelectorAll('.telegraph-content-toggle-level');
                                    toggles.forEach(el => el.remove());
                                    
                                    // 处理换行
                                    clone.querySelectorAll('br').forEach(br => br.replaceWith('\\n'));
                                    
                                    news.push({
                                        timeStr: tEl.innerText.trim(),
                                        content: clone.innerText.trim(),
                                        link: aEl ? aEl.getAttribute('href') : ""
                                    });
                                }
                            }
                        });
                        return news;
                    }
                ''')

                if not items_data:
                    print("[!] 暂未探测到新闻条目，等待加载...")
                else:
                    # 3. 时间与跨天逻辑处理
                    date_cursor = datetime.now().date()
                    last_time_val = time(23, 59, 59)
                    
                    for it in items_data:
                        try:
                            # 转换时间（HH:mm:ss）
                            current_time = datetime.strptime(it['timeStr'], "%H:%M:%S").time()
                            
                            # 跨天判定
                            if current_time > last_time_val:
                                date_cursor -= timedelta(days=1)
                                
                            last_time_val = current_time
                            full_dt = datetime.combine(date_cursor, current_time)

                            # 检查是否触及截止线
                            if full_dt < self.target_dt:
                                finished = True
                                break

                            # 去重并保存
                            news_id = it['link'] if it['link'] else f"{it['timeStr']}_{it['content'][:20]}"
                            if news_id not in self.seen_ids:
                                self.results.append({
                                    "dt": full_dt,
                                    "display_time": full_dt.strftime("%Y-%m-%d %H:%M:%S"),
                                    "content": it['content'],
                                    "link": "https://www.cls.cn" + it['link'] if it['link'] else "N/A"
                                })
                                self.seen_ids.add(news_id)
                        except Exception as e:
                            continue

                if finished:
                    print("[+] 已触及历史截止边界，停止抓取。")
                    break

                # 4. 执行加载更多
                print(f"[*] 第 {round_count} 轮：当前已采集 {len(self.results)} 条，最远时间点: {items_data[-1]['timeStr'] if items_data else 'N/A'}")
                try:
                    page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    time_module.sleep(1)
                    
                    load_more = page.get_by_text("加载更多").first
                    if load_more.is_visible():
                        load_more.click()
                        time_module.sleep(2.5)
                    else:
                        page.mouse.wheel(0, 3000)
                        time_module.sleep(2)
                except Exception as e:
                    print(f"[*] 翻页交互微调: {e}")
                    break
                
                round_count += 1

            browser.close()
            self._print_report()

    def _print_report(self):
        print("\n" + " 最终采集报表 ".center(70, "="))
        # 统一按时间从新到旧排序输出
        final_list = sorted(self.results, key=lambda x: x['dt'], reverse=True)
        for i, news in enumerate(final_list, 1):
            print(f"[{i}] {news['display_time']}")
            print(f"【正文】: {news['content']}")
            print(f"【详情】: {news['link']}")
            print("-" * 70)
        print(f"[*] 采集结束。共计获取红字快讯 {len(final_list)} 条。")


if __name__ == "__main__":
    spider = ClsSyncSpider()
    try:
        spider.scrape()
    except KeyboardInterrupt:
        print("\n[!] 运行被手动中断")