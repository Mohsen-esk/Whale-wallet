from selenium import webdriver
from selenium.webdriver.common.by import By
from selenium.webdriver.chrome.options import Options
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException, NoSuchElementException
import time
import re
import os
import json

class WhaleTracker:
    def __init__(self, wallet_address):
        self.chrome_options = Options()
        # self.chrome_options.add_argument("--headless")
        self.chrome_options.add_argument("--no-sandbox")
        self.chrome_options.add_argument("--disable-dev-shm-usage")
        self.chrome_options.add_argument("--disable-gpu")
        self.chrome_options.add_argument("--window-size=1920,1080")
        self.chrome_options.add_argument("--disable-blink-features=AutomationControlled")
        self.chrome_options.add_experimental_option("excludeSwitches", ["enable-automation"])
        self.chrome_options.add_experimental_option('useAutomationExtension', False)
        
        self.driver = None
        self.wallet_address = wallet_address
        self.url = f"https://hyperdash.info/trader/{self.wallet_address}"
        self.cache_dir = "cache"
        self.cache_path = os.path.join(self.cache_dir, f"{self.wallet_address}.json")
        
    def start_driver(self):
        try:
            self.driver = webdriver.Chrome(options=self.chrome_options)
            # Hide automation indicators
            self.driver.execute_script("Object.defineProperty(navigator, 'webdriver', {get: () => undefined})")
            return True
        except Exception as e:
            print(f"❌ Error starting browser: {e}")
            return False
    
    def load_page(self):
        try:
            self.driver.get(self.url)
            
            # Wait for page to load completely
            WebDriverWait(self.driver, 10).until(
                lambda d: d.execute_script("return document.readyState") == "complete"
            )
            
            return True
        except Exception as e:
            print(f"❌ Error loading page {self.url}: {e}")
            return False
    
    def get_live_positions(self):
        if not self.start_driver():
            return None
        positions = None
        try:
            if self.load_page():
                positions = self._get_clean_table_data()
        finally:
            if self.driver:
                self.driver.quit()
        return positions

    def _get_clean_table_data(self):
        try:
            # Multiple strategies to find the table
            table_selectors = [
                "//table",
                "//div[@class='overflow-x-auto']//table",
                "//div[contains(@class, 'table')]//table",
                "//div[contains(@class, 'p-6')]//table",
                "//div[contains(@class, 'positions')]//table",
                "//div[contains(@class, 'trading')]//table",
            ]
            
            table_element = None
            for selector in table_selectors:
                try:
                    table_element = WebDriverWait(self.driver, 5).until(
                        EC.presence_of_element_located((By.XPATH, selector))
                    )
                    break
                except TimeoutException:
                    continue
            
            if not table_element:
                # Check for specific text indicators
                body_text = self.driver.find_element(By.TAG_NAME, "body").text[:500]
                if "No positions" in body_text or "No open positions" in body_text:
                    return []
                return []
            
            # Wait for table rows to be populated
            time.sleep(3)
            
            rows = table_element.find_elements(By.TAG_NAME, "tr")
            
            if len(rows) <= 1:  # Only header row
                return []
            
            positions = []
            for i, row in enumerate(rows[1:], 1):  # Skip header row
                position = self._parse_row_data(row)
                if position:
                    positions.append(position)
            
            return positions
            
        except TimeoutException:
            return []
        except Exception as e:
            print(f"❌ Error getting table data: {e}")
            return []

    def _safe_get_text(self, element, selector):
        try:
            found_element = element.find_element(By.XPATH, selector)
            return found_element.text.strip()
        except NoSuchElementException:
            return ""

    def _safe_get_float(self, text):
        if not text:
            return 0.0
        try:
            # Remove currency symbols, commas, and other non-numeric characters except dots and minus
            cleaned = re.sub(r'[^\d.-]', '', text)
            return float(cleaned) if cleaned else 0.0
        except (ValueError, TypeError):
            return 0.0

    def _parse_row_data(self, row):
        try:
            cells = row.find_elements(By.TAG_NAME, "td")
            
            if len(cells) < 4:  # Minimum required cells
                return None
            
            # Try different parsing strategies based on cell count
            if len(cells) >= 6:
                # Strategy 1: Standard 6+ column layout
                asset_text = cells[0].text.strip()
                
                # Extract asset name (might be in a link or span)
                asset = self._safe_get_text(cells[0], ".//a") or asset_text.split()[0] if asset_text else ""
                
                if not asset:
                    return None

                # Extract size value only (first line before newline)
                size_text = cells[2].text.strip()
                size = size_text.split('\n')[0] if '\n' in size_text else size_text

                position = {
                    'asset': asset,
                    'leverage': self._safe_get_text(cells[0], ".//span") or "1x",
                    'type': self._safe_get_text(cells[1], ".//span") or cells[1].text.strip(),
                    'size': size,
                    'pnl_amount': self._safe_get_float(self._safe_get_text(cells[3], ".//span[1]") or cells[3].text),
                    'pnl_percent': self._safe_get_float(self._safe_get_text(cells[3], ".//span[2]") or "0"),
                    'entry_price': self._safe_get_float(cells[4].text) if len(cells) > 4 else 0.0,
                    'current_price': self._safe_get_float(cells[5].text) if len(cells) > 5 else 0.0,
                }
            else:
                # Strategy 2: Minimal layout
                asset = cells[0].text.strip().split()[0]
                if not asset:
                    return None
                    
                position = {
                    'asset': asset,
                    'leverage': "1x",
                    'type': cells[1].text.strip() if len(cells) > 1 else "UNKNOWN",
                    'size': cells[2].text.strip() if len(cells) > 2 else "0",
                    'pnl_amount': self._safe_get_float(cells[3].text) if len(cells) > 3 else 0.0,
                    'pnl_percent': 0.0,
                    'entry_price': 0.0,
                    'current_price': 0.0,
                }
            
            return position
            
        except Exception as e:
            return None

    def _get_position_id(self, position):
        asset = position.get('asset', 'N/A')
        pos_type = position.get('type', 'N/A')
        entry_price = position.get('entry_price')
        if entry_price:
            return f"{asset}-{pos_type}-{entry_price}"
        return f"{asset}-{pos_type}"

    def check_for_updates(self):
        is_first_run = not os.path.exists(self.cache_path)
        
        old_positions = []
        if not is_first_run:
            try:
                with open(self.cache_path, 'r', encoding='utf-8') as f:
                    old_positions = json.load(f)
            except (json.JSONDecodeError, IOError):
                print(f"⚠️ Corrupt cache file for {self.wallet_address}, will be overwritten.")
        
        old_position_ids = {self._get_position_id(p) for p in old_positions}
        
        new_positions = self.get_live_positions()
        
        if new_positions is None:
             print(f"⚠️ Could not fetch new data for {self.wallet_address}. Keeping existing cache.")
             return

        if is_first_run:
            self._print_full_report(new_positions)
        else:
            newly_opened = []
            newly_closed = []
            
            # Check for new positions
            new_position_ids = {self._get_position_id(p) for p in new_positions}
            for pos in new_positions:
                if self._get_position_id(pos) not in old_position_ids:
                    newly_opened.append(pos)
            
            # Check for closed positions
            for old_pos in old_positions:
                if self._get_position_id(old_pos) not in new_position_ids:
                    newly_closed.append(old_pos)
            
            if newly_opened:
                self._print_notification(newly_opened, "OPENED")
            
            if newly_closed:
                self._print_notification(newly_closed, "CLOSED")
            
            if not newly_opened and not newly_closed:
                timestamp = time.strftime('%H:%M:%S')
                if len(new_positions) > 0:
                    print(f"[{timestamp}] No changes for {self.wallet_address[:10]}... (Active positions: {len(new_positions)})")
                else:
                    print(f"[{timestamp}] No active positions for {self.wallet_address[:10]}...")
        
        try:
            os.makedirs(self.cache_dir, exist_ok=True)
            with open(self.cache_path, 'w', encoding='utf-8') as f:
                json.dump(new_positions, f, ensure_ascii=False, indent=4)
        except IOError as e:
            print(f"❌ Error updating cache file {self.cache_path}: {e}")

    def _print_notification(self, positions, action_type):
        if action_type == "OPENED":
            print("\n" + "🚨" * 20)
            print(f"🚨 NEW POSITION(S) OPENED for {self.wallet_address}")
            print("="*70)
        else:  # CLOSED
            print("\n" + "🔥" * 20)
            print(f"🔥 POSITION(S) CLOSED for {self.wallet_address}")
            print("="*70)
            
        for i, pos in enumerate(positions, 1):
            print(f"\n📊 Position #{i}")
            print("-" * 30)
            self._print_single_position_details(pos, action_type)
            
        if action_type == "OPENED":
            print("🚨" * 20 + "\n")
        else:
            print("🔥" * 20 + "\n")
    
    def _print_full_report(self, positions):
        print("\n" + "="*70)
        print(f"🐋 Initial Report for: {self.wallet_address}")
        print("="*70)
        
        if not positions:
            print("❌ No open positions found.")
            return
            
        for i, pos in enumerate(positions, 1):
            print(f"\n📊 Position #{i}")
            print("-" * 30)
            self._print_single_position_details(pos)
        
        print(f"\n✅ Total positions found: {len(positions)}")

    def _print_single_position_details(self, pos, action_type="OPENED"):
        status_emoji = "🚨" if action_type == "OPENED" else "🔥"
        print(f"💎 Asset: {pos.get('asset', 'N/A')} {status_emoji}")
        pos_type = pos.get('type', 'N/A')
        type_emoji = "🟢" if pos_type.upper() == 'LONG' else "🔴"
        print(f"📈 Type: {type_emoji} {pos_type}")
        print(f"⚡ Leverage: {pos.get('leverage', 'N/A')}")
        print(f"📏 Size: {pos.get('size', 'N/A')}")
        print(f"🎯 Entry Price: ${pos.get('entry_price', 0):,.2f}")
        print(f"💰 Current Price: ${pos.get('current_price', 0):,.2f}")
        pnl_percent = pos.get('pnl_percent', 0)
        pnl_emoji = "🟢" if pnl_percent >= 0 else "🔴"
        pnl_sign = "+" if pnl_percent >= 0 else ""
        print(f"📊 PnL: {pnl_emoji} {pnl_sign}{pnl_percent:.2f}%")
        pnl_amount = pos.get('pnl_amount', 0)
        amount_emoji = "🟢" if pnl_amount >= 0 else "🔴"
        amount_sign = "+" if pnl_amount >= 0 else "-"
        print(f"💵 Amount: {amount_emoji} {amount_sign}${abs(pnl_amount):,.2f}")
        
        if action_type == "CLOSED":
            print(f"🔚 Status: POSITION CLOSED")
        else:
            print(f"🔛 Status: POSITION ACTIVE")

if __name__ == "__main__":
    wallets_to_track = [
        "0xebb258660bfb0385ba14625f6876dafc4b9b0a03",
    ]
    CHECK_INTERVAL = 600  # 10 minutes instead of 5

    CACHE_DIR = "cache"
    if not os.path.exists(CACHE_DIR):
        os.makedirs(CACHE_DIR)

    print("🤖 Whale Monitoring Bot Started...")
    while True:
        print(f"\n--- Starting new check cycle at {time.strftime('%Y-%m-%d %H:%M:%S')} ---")
        for wallet_address in wallets_to_track:
            try:
                tracker = WhaleTracker(wallet_address=wallet_address)
                tracker.check_for_updates()
            except Exception as e:
                print(f"🔥🔥 An unexpected error occurred while tracking {wallet_address}: {e}")
        
        print(f"--- Cycle complete. Waiting for {CHECK_INTERVAL//60} minutes ({CHECK_INTERVAL} seconds)... ---")
        time.sleep(CHECK_INTERVAL)