"""
戦闘エンジン本体。

公開窓口は core.engine。利用側（characters/ や gear/、実行スクリプト）は
基本的に `from core.engine import ...` でアクセスする。

このファイル自体は core を import 可能なパッケージにするためのマーカーであり、
re-export はあえて持たない。窓口を engine.py の一箇所に保つため。
"""
