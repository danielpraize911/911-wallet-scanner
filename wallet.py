#!/usr/bin/env python3
"""
Professional Solana Wallet Scanner
Scans multiple Solana wallets for balances using BIP39 seed phrases
- Derives Solana keypairs from BIP39 mnemonics
- Checks balances on Solana networks via free RPC
- Only displays wallets with balance > 0
- Professional logging and error handling

Usage:
  python wallet.py --wallets 1000 --devnet
  python wallet.py -w 5000 -m 0.001 --batch-size 50
"""
import os
import asyncio
import argparse
import logging
import time
from typing import List, Tuple, Optional
from dataclasses import dataclass
from concurrent.futures import ThreadPoolExecutor, as_completed

from mnemonic import Mnemonic
from solana.rpc.async_api import AsyncClient
from solders.keypair import Keypair
from solders.pubkey import Pubkey

# -------------------------
# Configuration & Constants
# -------------------------
DEFAULT_RPC_URL = os.getenv("SOLANA_RPC_URL", "https://api.mainnet-beta.solana.com")
DEFAULT_BATCH_SIZE = 100
DEFAULT_MAX_WORKERS = 10
DEFAULT_MIN_BALANCE = 0.001  # Minimum balance in SOL to report

# Setup logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(levelname)s - %(message)s',
    handlers=[
        logging.FileHandler('wallet_scanner.log'),
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

# Setup phrase logging (separate file for seed phrases)
phrase_logger = logging.getLogger('phrase_logger')
phrase_logger.setLevel(logging.INFO)
phrase_handler = logging.FileHandler('seed_phrases.log')
phrase_handler.setFormatter(logging.Formatter('%(asctime)s - %(message)s'))
phrase_logger.addHandler(phrase_handler)
phrase_logger.propagate = False  # Don't duplicate in main log

@dataclass
class ScanConfig:
    rpc_url: str = DEFAULT_RPC_URL
    batch_size: int = DEFAULT_BATCH_SIZE
    max_workers: int = DEFAULT_MAX_WORKERS
    min_balance: float = DEFAULT_MIN_BALANCE
    network: str = "mainnet"

@dataclass
class WalletResult:
    mnemonic: str
    public_key: str
    balance: float
    balance_usd: Optional[float] = None

class SolanaWalletScanner:
    def __init__(self, config: ScanConfig):
        self.config = config
        self.mnemo = Mnemonic("english")

        # Safety check
        if "mainnet" in config.rpc_url:
            config.network = "mainnet"
        elif "devnet" in config.rpc_url:
            config.network = "devnet"
        else:
            config.network = "custom"

    def derive_keypair_from_mnemonic(self, mnemonic_phrase: str) -> Keypair:
        """Derive Solana keypair from BIP39 mnemonic."""
        seed_bytes = self.mnemo.to_seed(mnemonic_phrase)
        seed32 = seed_bytes[:32]
        return Keypair.from_seed(seed32)

    def generate_mnemonic(self, strength_bits: int = 128) -> str:
        """Generate a BIP39 mnemonic (128 bits -> 12 words)."""
        return self.mnemo.generate(strength=strength_bits)

    async def check_balance(self, pubkey_str: str, client: AsyncClient) -> float:
        """Check SOL balance for a public key."""
        try:
            # Convert string to Pubkey object
            pubkey = Pubkey.from_string(pubkey_str)
            resp = await client.get_balance(pubkey)
            lamports = resp.value
            return lamports / 1e9
        except Exception as e:
            logger.error(f"Error checking balance for {pubkey_str}: {e}")
            return 0.0

    async def scan_batch(self, batch_size: int) -> List[WalletResult]:
        """Scan a batch of randomly generated wallets."""
        results = []
        client = AsyncClient(self.config.rpc_url)

        try:
            for _ in range(batch_size):
                # Generate wallet
                mnemonic = self.generate_mnemonic(128)
                keypair = self.derive_keypair_from_mnemonic(mnemonic)
                pubkey = str(keypair.pubkey())

                # Log the phrase being tried
                phrase_logger.info(f"Testing phrase: {mnemonic} -> Public Key: {pubkey}")

                # Check balance
                balance = await self.check_balance(pubkey, client)

                if balance >= self.config.min_balance:
                    result = WalletResult(
                        mnemonic=mnemonic,
                        public_key=pubkey,
                        balance=balance
                    )
                    results.append(result)
                    logger.info(f"Found wallet with balance: {balance:.9f} SOL - {pubkey}")
                    phrase_logger.info(f"*** BALANCE FOUND ***: {mnemonic} -> {pubkey} = {balance:.9f} SOL")
                else:
                    phrase_logger.info(f"No balance: {mnemonic} -> {pubkey} = {balance:.9f} SOL")
        finally:
            await client.close()

        return results

    async def scan_wallets(self, total_wallets: int) -> List[WalletResult]:
        """Scan multiple wallets in batches."""
        all_results = []
        batches = (total_wallets + self.config.batch_size - 1) // self.config.batch_size

        logger.info(f"Starting scan of {total_wallets} wallets in {batches} batches")
        logger.info(f"Network: {self.config.network}")
        logger.info(f"RPC URL: {self.config.rpc_url}")
        logger.info(f"Minimum balance threshold: {self.config.min_balance} SOL")

        start_time = time.time()

        for batch in range(batches):
            batch_start = time.time()
            batch_size = min(self.config.batch_size, total_wallets - batch * self.config.batch_size)

            logger.info(f"Scanning batch {batch + 1}/{batches} ({batch_size} wallets)...")

            # Run batch scan
            batch_results = await self.scan_batch(batch_size)
            all_results.extend(batch_results)

            batch_time = time.time() - batch_start
            wallets_per_second = batch_size / batch_time if batch_time > 0 else 0

            logger.info(f"Batch {batch + 1} completed in {batch_time:.2f}s "
                       f"({wallets_per_second:.1f} wallets/s). "
                       f"Found {len(batch_results)} wallets with balance.")

        total_time = time.time() - start_time
        logger.info(f"Scan completed in {total_time:.2f}s. Total wallets with balance: {len(all_results)}")

        return all_results

    def print_results(self, results: List[WalletResult]):
        """Print scan results in a formatted way."""
        if not results:
            print("\n*** No wallets with balance found. ***")
            return

        print(f"\n*** Found {len(results)} wallet(s) with balance >= {self.config.min_balance} SOL ***\n")
        print("=" * 80)

        for i, result in enumerate(results, 1):
            print(f"Wallet #{i}")
            print(f"  Public Key: {result.public_key}")
            print(f"  Balance: {result.balance:.9f} SOL")
            print(f"  Mnemonic: {result.mnemonic}")
            print(f"  *** WARNING: Keep this mnemonic secure and never share it! ***")
            print("-" * 80)

    def run_scan(self, total_wallets: int):
        """Run the complete wallet scanning process."""
        print("\n*** Solana Wallet Scanner - Professional Version ***")
        print(f"Scanning {total_wallets:,} wallets on {self.config.network}")
        print(f"Minimum balance threshold: {self.config.min_balance} SOL")
        print("Log files: wallet_scanner.log, seed_phrases.log")
        print("\n*** ETHICS WARNING: Only scan wallets you own or have permission to access. ***")
        print("*** Do NOT use this tool for unauthorized wallet scanning. ***\n")

        results = asyncio.run(self.scan_wallets(total_wallets))
        self.print_results(results)

        return results

# -------------------------
# Main Function
# -------------------------
def main():
    parser = argparse.ArgumentParser(description="Professional Solana Wallet Scanner")
    parser.add_argument(
        "--wallets", "-w",
        type=int,
        default=1000,
        help=f"Number of wallets to scan (default: {DEFAULT_BATCH_SIZE})"
    )
    parser.add_argument(
        "--batch-size", "-b",
        type=int,
        default=DEFAULT_BATCH_SIZE,
        help=f"Batch size for scanning (default: {DEFAULT_BATCH_SIZE})"
    )
    parser.add_argument(
        "--rpc-url", "-r",
        type=str,
        default=DEFAULT_RPC_URL,
        help=f"Solana RPC URL (default: {DEFAULT_RPC_URL})"
    )
    parser.add_argument(
        "--min-balance", "-m",
        type=float,
        default=DEFAULT_MIN_BALANCE,
        help=f"Minimum balance in SOL to report (default: {DEFAULT_MIN_BALANCE})"
    )
    parser.add_argument(
        "--workers", "-t",
        type=int,
        default=DEFAULT_MAX_WORKERS,
        help=f"Maximum worker threads (default: {DEFAULT_MAX_WORKERS})"
    )
    parser.add_argument(
        "--devnet",
        action="store_true",
        help="Use Solana devnet instead of mainnet"
    )

    args = parser.parse_args()

    # Override RPC URL if devnet is specified
    if args.devnet:
        args.rpc_url = "https://api.devnet.solana.com"

    # Create configuration
    config = ScanConfig(
        rpc_url=args.rpc_url,
        batch_size=args.batch_size,
        max_workers=args.workers,
        min_balance=args.min_balance
    )

    # Create scanner and run
    scanner = SolanaWalletScanner(config)
    scanner.run_scan(args.wallets)

if __name__ == "__main__":
    main()
