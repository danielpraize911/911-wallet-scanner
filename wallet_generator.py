import os
import json
import hashlib
import hmac
import ecdsa
import base58
import requests
from mnemonic import Mnemonic
from bip32utils import BIP32Key
from bip32utils import BIP32_HARDEN
from eth_account import Account
from web3 import Web3
import binascii
import csv
import time
from datetime import datetime
from typing import Dict, List, Tuple, Optional

# Initialize Web3 for EVM chains
w3 = Web3()

class WalletGenerator:
    def __init__(self):
        self.mnemo = Mnemonic("english")
        self.derivation_paths = {
            'BTC': "m/44'/0'/0'/0",
            'ETH': "m/44'/60'/0'/0",
            'BNB': "m/44'/714'/0'/0",
            'MATIC': "m/44'/966'/0'/0"
        }
        
    def get_eth_price(self) -> float:
        """Get the current price of ETH in USD using CoinGecko API."""
        try:
            response = requests.get("https://api.coingecko.com/api/v3/simple/price?ids=ethereum&vs_currencies=usd", timeout=10)
            if response.status_code == 200:
                return response.json().get('ethereum', {}).get('usd', 0)
            return 0
        except Exception as e:
            print(f"  Could not fetch ETH price: {str(e)[:100]}...")
            return 0
            
    def get_web3_instance(self):
        """Get a Web3 instance with retry logic and fallback RPC endpoints."""
        rpc_endpoints = [
            "https://eth.llamarpc.com",
            "https://ethereum.publicnode.com",
            "https://rpc.ankr.com/eth"
        ]
        
        for rpc_url in rpc_endpoints:
            try:
                w3 = Web3(Web3.HTTPProvider(rpc_url, request_kwargs={'timeout': 10}))
                if w3.is_connected():
                    return w3
                print(f"  Could not connect to {rpc_url}, trying next...")
            except Exception as e:
                print(f"  Error with {rpc_url}: {str(e)[:100]}...")
                continue
        
        raise Exception("All RPC endpoints failed. Please check your internet connection.")
    
    def check_evm_balance(self, address: str) -> float:
        """Check ETH balance using Web3 with multiple fallback RPC endpoints."""
        try:
            w3 = self.get_web3_instance()
            checksum_address = Web3.to_checksum_address(address)
            balance_wei = w3.eth.get_balance(checksum_address)
            return float(w3.from_wei(balance_wei, 'ether'))
        except Exception as e:
            print(f"Error checking balance: {str(e)[:100]}...")
            return 0.0

    def generate_mnemonic(self, strength: int = 128) -> str:
        """Generate a BIP39 mnemonic phrase."""
        return self.mnemo.generate(strength=strength)
    
    def mnemonic_to_seed(self, mnemonic: str, passphrase: str = "") -> bytes:
        """Convert mnemonic to seed."""
        return self.mnemo.to_seed(mnemonic, passphrase=passphrase)
    
    def generate_btc_wallet(self, mnemonic: str, index: int = 0) -> Dict[str, str]:
        """Generate a Bitcoin wallet from mnemonic."""
        seed = self.mnemonic_to_seed(mnemonic)
        key = BIP32Key.fromEntropy(seed)
        
        # Derive the path for BTC
        path = self.derivation_paths['BTC'].split('/')
        for p in path[1:]:
            if p.endswith("'"):
                key = key.ChildKey(int(p[:-1]) + BIP32_HARDEN)
            else:
                key = key.ChildKey(int(p))
        
        # Generate addresses for different formats
        private_key = key.PrivateKey().hex()
        public_key = key.PublicKey().hex()
        
        # Generate addresses (simplified for example)
        address = key.Address()  # Legacy P2PKH
        
        return {
            'mnemonic': mnemonic,
            'private_key': private_key,
            'public_key': public_key,
            'address': address,
            'type': 'BTC'
        }
    
    def generate_evm_wallet(self, mnemonic: str = None, index: int = 0, check_balance: bool = False) -> Dict[str, str]:
        """Generate an EVM-compatible wallet (ETH, BNB, MATIC, etc.)."""
        try:
            if mnemonic:
                # If mnemonic is provided, derive the private key from it
                seed = self.mnemo.to_seed(mnemonic)
                # Use the first 32 bytes of the seed as the private key
                private_key = seed[:32]
                # Create account from private key
                account = Account.from_key(private_key)
            else:
                # Generate a new random account
                account = Account.create()
                private_key = account.key
            
            # Get the public key directly from the private key
            private_key_bytes = account.key
            if hasattr(private_key_bytes, 'private_key'):
                # Handle the case where key is an object with private_key attribute
                private_key_bytes = private_key_bytes.private_key
            
            # Create a signing key from the private key
            signing_key = ecdsa.SigningKey.from_string(
                private_key_bytes, 
                curve=ecdsa.SECP256k1
            )
            
            # Get the verifying key (public key)
            verifying_key = signing_key.get_verifying_key()
            public_key = verifying_key.to_string().hex()
            
            wallet_info = {
                'mnemonic': mnemonic if mnemonic else "Not stored",
                'private_key': account.key.hex(),
                'public_key': public_key,
                'address': account.address,
                'type': 'EVM',
                'balance': 0.0
            }
            
            if check_balance:
                balance = self.check_evm_balance(account.address)
                wallet_info['balance'] = balance
                wallet_info['balance_str'] = f"{balance:.6f} ETH"
            
            return wallet_info
            
        except Exception as e:
            print(f"Error in generate_evm_wallet: {str(e)}")
            raise

    def check_btc_balance(self, address: str) -> float:
        """Check BTC balance using a blockchain explorer API."""
        try:
            response = requests.get(f"https://blockchain.info/balance?active={address}")
            if response.status_code == 200:
                data = response.json()
                return data.get(address, {}).get('final_balance', 0) / 100000000  # Convert satoshis to BTC
            return 0
        except Exception as e:
            print(f"Error checking BTC balance: {e}")
            return 0
    
    def recover_wallet(self, partial_mnemonic: str) -> List[Dict[str, str]]:
        """Attempt to recover a wallet from a partial mnemonic."""
        words = partial_mnemonic.split()
        missing = [i for i, word in enumerate(words) if word == '*']
        
        if not missing:
            # No missing words, just validate the mnemonic
            if self.mnemo.check(' '.join(words)):
                return [self.generate_btc_wallet(' '.join(words))]
            return []
        
        # For simplicity, we'll just show the first few possibilities
        results = []
        with open('bip39_wordlist.txt', 'r') as f:
            wordlist = [w.strip() for w in f.readlines()]
        
        # Just try the first 10 words as an example
        for word in wordlist[:10]:
            test_phrase = words.copy()
            test_phrase[missing[0]] = word
            test_phrase_str = ' '.join(test_phrase)
            
            if self.mnemo.check(test_phrase_str):
                results.append(self.generate_btc_wallet(test_phrase_str))
                break  # Just return the first valid one for this example
        
        return results

def print_wallet(wallet: Dict[str, str]):
    """Print wallet information in a formatted way."""
    print("\n" + "="*80)
    print(f"{'Wallet Type:':<15} {wallet.get('type', 'Unknown')}")
    if 'mnemonic' in wallet and wallet['mnemonic'] != "Not stored":
        print(f"{'Mnemonic:':<15} {wallet['mnemonic']}")
    print(f"{'Address:':<15} {wallet.get('address', 'N/A')}")
    print(f"{'Private Key:':<15} {wallet.get('private_key', 'N/A')}")
    if 'public_key' in wallet:
        print(f"{'Public Key:':<15} {wallet['public_key'][:30]}...")
    if 'balance' in wallet:
        balance = wallet.get('balance', 0)
        if balance > 0:
            print(f"{'Balance:':<15} {wallet.get('balance_str', '0.0')} 🎉")
        else:
            print(f"{'Balance:':<15} {wallet.get('balance_str', '0.0')}")
    print("="*80 + "\n")

def main():
    print("\n" + "="*60)
    print("  Crypto Wallet Generator & Recovery Tool")
    print("="*60 + "\n")
    
    wallet_gen = WalletGenerator()
    
    while True:
        print("\nMenu:")
        print("1. Generate a new Bitcoin wallet")
        print("2. Generate a new EVM wallet (ETH, BNB, MATIC, etc.)")
        print("3. Check Bitcoin balance")
        print("4. Check EVM balance")
        print("5. Recover wallet from mnemonic")
        print("6. Auto-scan for funded wallets")
        print("7. Exit")
        
        choice = input("\nSelect an option (1-7): ").strip()
        
        try:
            if choice == '1':
                # Generate Bitcoin wallet
                mnemonic = wallet_gen.generate_mnemonic()
                wallet = wallet_gen.generate_btc_wallet(mnemonic)
                print("\nGenerated Bitcoin Wallet:")
                print_wallet(wallet)
                
            elif choice == '2':
                # Generate EVM wallet
                mnemonic = wallet_gen.generate_mnemonic()
                wallet = wallet_gen.generate_evm_wallet(mnemonic, check_balance=True)
                print("\nGenerated EVM Wallet:")
                print_wallet(wallet)
                
            elif choice == '3':
                # Check BTC balance
                address = input("Enter Bitcoin address: ").strip()
                balance = wallet_gen.check_btc_balance(address)
                print(f"\nBalance for {address}: {balance:.8f} BTC")
                
            elif choice == '4':
                # Check EVM balance
                address = input("Enter EVM address: ").strip()
                balance = wallet_gen.check_evm_balance(address)
                print(f"\nBalance for {address}: {balance:.6f} ETH")
                
            elif choice == '5':
                # Recover wallet
                print("\nEnter mnemonic with '*' for missing words (e.g., 'word1 * word3 *'):")
                partial_mnemonic = input("> ").strip()
                wallets = wallet_gen.recover_wallet(partial_mnemonic)
                
                if wallets:
                    print("\nFound wallet(s):")
                    for wallet in wallets:
                        print_wallet(wallet)
                else:
                    print("\nNo valid wallets found with that mnemonic.")
                
            elif choice == '6':
                def save_to_csv(wallet_data, eth_price, filename="funded_wallets.csv"):
                    """Save wallet data to a CSV file."""
                    file_exists = os.path.isfile(filename)
                    
                    with open(filename, mode='a', newline='') as file:
                        fieldnames = ['timestamp', 'type', 'address', 'private_key', 'public_key', 'mnemonic', 'balance_eth', 'value_usd']
                        writer = csv.DictWriter(file, fieldnames=fieldnames)
                        
                        if not file_exists:
                            writer.writeheader()
                            
                        writer.writerow({
                            'timestamp': datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            'type': wallet_data.get('type', 'EVM'),
                            'address': wallet_data.get('address', ''),
                            'private_key': wallet_data.get('private_key', ''),
                            'public_key': wallet_data.get('public_key', ''),
                            'mnemonic': wallet_data.get('mnemonic', 'Not stored'),
                            'balance_eth': wallet_data.get('balance', 0),
                            'value_usd': wallet_data.get('balance', 0) * eth_price
                        })
                
                print("\nAuto-scanning for funded wallets...")
                max_attempts = 50
                found = False
                
                for i in range(1, max_attempts + 1):
                    print(f"\nAttempt {i}/{max_attempts}...")
                    wallet = wallet_gen.generate_evm_wallet(check_balance=True)
                    
                    if wallet['balance'] > 0:
                        eth_price = wallet_gen.get_eth_price()
                        usd_value = wallet['balance'] * eth_price
                        
                        print("\nGenerated EVM Wallet:")
                        print("\n" + "="*80)
                        print(f"{'Wallet Type:':<15} {wallet.get('type', 'EVM')}")
                        if 'mnemonic' in wallet and wallet['mnemonic'] != "Not stored":
                            print(f"{'Mnemonic:':<15} {wallet['mnemonic']}")
                        print(f"{'Address:':<15} {wallet.get('address', 'N/A')}")
                        print(f"{'Private Key:':<15} {wallet.get('private_key', 'N/A')}")
                        if 'public_key' in wallet:
                            print(f"{'Public Key:':<15} {wallet['public_key']}")
                        
                        print("\n" + "-"*80)
                        print(f"{'Balance:':<15} {wallet['balance']:.6f} ETH")
                        print(f"{'Value:':<15} ${usd_value:,.2f} USD (1 ETH = ${eth_price:,.2f})")
                        print("="*80 + "\n")
                        
                        # Save to CSV
                        save_to_csv(wallet, eth_price)
                        print(f"✅ Wallet details saved to funded_wallets.csv")
                        
                        found = True
                        break
                    else:
                        print(f"  No balance found for {wallet['address']}...")
                
                if not found:
                    print(f"\nNo funded wallets found after {max_attempts} attempts.")
                
                input("\nPress Enter to continue...")
                
            elif choice == '7':
                print("\nExiting...")
                break
                
            else:
                print("\nInvalid choice. Please try again.")
                
        except Exception as e:
            print(f"\nAn error occurred: {e}")
            
        input("\nPress Enter to continue...")

if __name__ == "__main__":
    # Install required packages if not already installed
    try:
        import ecdsa
        import base58
        from mnemonic import Mnemonic
        from bip32utils import BIP32Key
        from eth_account import Account
        from web3 import Web3
    except ImportError:
        print("Installing required packages...")
        import sys
        import subprocess
        subprocess.check_call([sys.executable, "-m", "pip", "install", 
                             "ecdsa", "base58", "mnemonic", "bip32utils", "eth-account", "web3"])
        print("\nPlease run the script again.")
        sys.exit(1)
    
    main()