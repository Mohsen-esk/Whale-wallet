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
        self.chrome_options.add_argument("--headless")
        self.chrome_options.add_argument("--no-sandbox")
        self.chrome_options.add_argument("--disable-dev-shm-usage")
        self.chrome_options.add_argument("--disable-gpu")
        self.chrome_options.add_argument("--window-size=1920,1080")

        self.driver = None
        self.wallet_address = wallet_address
        self.url = f"https://hyperdash.info/trader/{self.wallet_address}"
        self.cache_dir = "cache"
        self.cache_path = os.path.join(self.cache_dir, f"{self.wallet_address}.json")

    def start_driver(self):
        try:
            self.driver = webdriver.Chrome(options=self.chrome_options)
            return True
        except Exception as e:
            print(f"❌ Error starting browser: {e}")
            return False

    def load_page(self):
        try:
            self.driver.get(self.url)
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
            table_row_xpath = "//div[contains(@class, 'p-6')]//table/tbody/tr"

            # Wait for the initial presence of at least one row.
            # If this times out, it means there are no open positions.
            WebDriverWait(self.driver, 20).until(
                EC.presence_of_element_located((By.XPATH, table_row_xpath))
            )

            # Wait for the number of rows to stabilize
            last_row_count = 0
            stable_count = 0
            while stable_count < 3: # Require 3 checks (3 seconds) of stability
                current_rows = self.driver.find_elements(By.XPATH, table_row_xpath)
                current_row_count = len(current_rows)

                if current_row_count == last_row_count:
                    stable_count += 1
                else:
                    last_row_count = current_row_count
                    stable_count = 0 # Reset if count changes

                time.sleep(1)

            rows = self.driver.find_elements(By.XPATH, table_row_xpath)
            positions = []
            for row in rows:
                position = self._parse_row_data(row)
                if position:
                    positions.append(position)
            return positions
        except TimeoutException:
            # This means no positions were found within the initial 20s wait.
            print(f"ℹ️ No open positions found for {self.wallet_address}")
            return []
        except Exception as e:
            print(f"❌ Error getting table data: {e}")
            return None # Return None to indicate a failure, not an empty list.

    def _safe_get_text(self, element, selector):
        try:
            return element.find_element(By.XPATH, selector).text
        except NoSuchElementException:
            return ""

    def _safe_get_float(self, text):
        if not text:
            return 0.0
        try:
            return float(re.sub(r'[^\d.-]', '', text))
        except (ValueError, TypeError):
            return 0.0

    def _parse_row_data(self, row):
        cells = row.find_elements(By.TAG_NAME, "td")
        if len(cells) < 6:
            return None

        try:
            asset_element = cells[0].find_element(By.XPATH, ".//a")
            asset = asset_element.text
            if not asset: return None

            position = {
                'asset': asset,
                'leverage': self._safe_get_text(cells[0], ".//span"),
                'type': self._safe_get_text(cells[1], ".//span"),
                'pnl_amount': self._safe_get_float(self._safe_get_text(cells[3], ".//span[1]")),
                'pnl_percent': self._safe_get_float(self._safe_get_text(cells[3], ".//span[2]")),
                'entry_price': self._safe_get_float(cells[4].text),
                'current_price': self._safe_get_float(cells[5].text),
            }
            return position
        except Exception as e:
            print(f"❌ Error parsing row data for asset {asset}: {e}")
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
            for pos in new_positions:
                if self._get_position_id(pos) not in old_position_ids:
                    newly_opened.append(pos)

            if newly_opened:
                self._print_notification(newly_opened)
            else:
                timestamp = time.strftime('%H:%M:%S')
                print(f"[{timestamp}] No new positions for {self.wallet_address[:10]}... (Total: {len(new_positions)})")

        try:
            with open(self.cache_path, 'w', encoding='utf-8') as f:
                json.dump(new_positions, f, ensure_ascii=False, indent=4)
        except IOError as e:
            print(f"❌ Error updating cache file {self.cache_path}: {e}")

    def _print_notification(self, positions):
        print("\n" + "🚨" * 20)
        print(f"🚨 NEW POSITION(S) OPENED for {self.wallet_address}")
        print("="*70)
        for i, pos in enumerate(positions, 1):
            print(f"\n📊 Position #{i}")
            print("-" * 30)
            self._print_single_position_details(pos)
        print("🚨" * 20 + "\n")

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

    def _print_single_position_details(self, pos):
        print(f"💎 Asset: {pos.get('asset', 'N/A')}")
        pos_type = pos.get('type', 'N/A')
        type_emoji = "🟢" if pos_type == 'LONG' else "🔴"
        print(f"📈 Type: {type_emoji} {pos_type}")
        print(f"⚡ Leverage: {pos.get('leverage', 'N/A')}")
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

if __name__ == "__main__":
    wallets_to_track = [
        "0xebb258660bfb0385ba14625f6876dafc4b9b0a03",
    ]
    CHECK_INTERVAL = 300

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

        print(f"--- Cycle complete. Waiting for {CHECK_INTERVAL} seconds... ---")
        time.sleep(CHECK_INTERVAL)