"""Figures for the final indexed control. Run only after all timings complete."""
import json
from .experiment import ROOT
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np

def main():
    base=ROOT/'results/index_control'
    assert json.loads((base/'completion.json').read_text(encoding='utf-8'))['passed']
    rows={r['config']:r for r in json.loads((base/'results.json').read_text(encoding='utf-8'))}
    labels=['J0','JE','MG','JET','MGT'];palette=['#557ca4','#dc9549','#629670','#976aa6','#447fa0']
    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':12})
    fig,axs=plt.subplots(2,2,figsize=(8,10),layout='constrained')
    panels=[('BAL: взвешенное время',[rows[k]['scores']['balanced']/1000 for k in labels],'Секунды'),
        ('Полный размер хранения',[rows[k]['total_bytes']/1024**2 for k in labels],'МиБ'),
        ('Топ-50 цитирований',[rows[k]['medians']['citation_top'] for k in labels],'Медиана, мс (лог. шкала)'),
        ('Запись: четыре пакета\nпо 100 строк',[sum(v['median_ms'] for v in rows[k]['writes'].values()) for k in labels],'Сумма медиан, мс')]
    for i,(ax,(title,values,ylabel)) in enumerate(zip(axs.flat,panels)):
        ax.bar(labels,values,color=palette);ax.set_title(title);ax.set_ylabel(ylabel)
        ax.grid(axis='y',alpha=.2);ax.set_axisbelow(True)
        if i==2:ax.set_yscale('log')
    dest=base/'figures';dest.mkdir(exist_ok=True)
    fig.savefig(dest/'index_control.png',dpi=180);plt.close(fig)
    print(dest/'index_control.png')

if __name__=='__main__':main()
