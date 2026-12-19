"""Construit matches.pkl à partir des fichiers bruts de ./raw."""
import warnings
warnings.filterwarnings("ignore")
import data
df = data.load_all()
df.to_pickle("matches.pkl")
print(f"{len(df)} matchs, du {df.date.min().date()} au {df.date.max().date()}")
