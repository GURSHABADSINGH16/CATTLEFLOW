"""Opens the New Sale screen on your REAL shop.db.

Run it with:   py run_shop.py

This is the real thing: every bill you save here goes into shop.db.
For practice with made-up data use  py demo_run.py  instead.
When this window is closed, a backup of shop.db is made automatically.
"""
import new_sale

new_sale.run("CattleFlow")
