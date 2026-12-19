"""Combinaison B + Elo puis recalibrage, paramètres réglés sur 2022-23 uniquement."""
import numpy as np, pandas as pd
from scipy.optimize import minimize
IDX={"H":0,"D":1,"A":2}
def P(d,m): return d[[f"{m}_p_h",f"{m}_p_d",f"{m}_p_a"]].values
def combine(d, w, temp, dbias):
    l = w*np.log(P(d,"B")) + (1-w)*np.log(P(d,"elo"))
    l = l/temp; l[:,1] += dbias
    e = np.exp(l - l.max(1,keepdims=True)); return e/e.sum(1,keepdims=True)
def ll(p,d):
    y=d.res.map(IDX).values; return -np.log(p[np.arange(len(y)),y]).mean()
v = pd.read_pickle("val.pkl")
f = lambda x: ll(combine(v, x[0], x[1], x[2]), v)
r = minimize(f, [0.5,1.0,0.0], bounds=[(0,1),(0.5,1.5),(-0.5,0.5)])
w,temp,db = r.x; print("poids B", round(w,3), "température", round(temp,3), "biais nul", round(db,3))
t = pd.read_pickle("predictions.pkl")
p = combine(t, w, temp, db)
for i,k in enumerate("hda"): t[f"C_p_{k}"]=p[:,i]
t.to_pickle("predictions.pkl")
import json; json.dump(dict(w=w,temp=temp,dbias=db), open("ensemble_params.json","w"))
