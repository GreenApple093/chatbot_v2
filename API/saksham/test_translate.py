# test_translate.py
import sys
sys.stdout.reconfigure(encoding="utf-8")

from translate import to_english, from_english

e, l = to_english('मला नोकरी शोधण्यासाठी मदत हवी आहे')
print(l, "|", e)
print(from_english("You can register at the Saksham centre in Bandra West.", l))