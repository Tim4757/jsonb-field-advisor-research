import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
import numpy as np
from .extended import OUT

def main(selection_only=False):
    scenarios=json.loads((OUT/'scenarios.json').read_text(encoding='utf-8'))
    scaling=json.loads((OUT/'scaling.json').read_text(encoding='utf-8'))
    assert len(scaling)==8 and all('test_speedup' in s['methods']['greedy'] for s in scenarios)
    dest=OUT/'figures';dest.mkdir(exist_ok=True)
    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':12})
    profiles=['balanced','filters','analytics','limited']
    titles=['BAL: смешанная','FIL: фильтры','ANA: аналитика','LIM: частый LIMIT']
    fig,axes=plt.subplots(2,2,figsize=(8,10),layout='constrained')
    fig.suptitle('Два варианта разработанного метода', fontsize=17, weight='bold')
    for p,title,ax in zip(profiles,titles,axes.flat):
        rows=[next(s for s in scenarios if s['profile']==p and s['budget']['name']==f'K{k}') for k in [1,2,3]]
        x=np.arange(3)
        for offset,method,label in [(-.18,'greedy','Жадный'),(.18,'frequency','Частотный')]:
            ax.bar(x+offset,[s['methods'][method]['test_speedup'] for s in rows],width=.35,label=label, color=("#22568A" if method=="greedy" else "#CC7026"), hatch=("//" if method=="frequency" else ""),edgecolor="white",linewidth=.4)
        ax.set_xticks(x,['K1','K2','K3']);ax.set(title=title,ylabel='Ускорение к J0')
        ax.axhline(1,color='black',linewidth=.7);ax.grid(axis='y',alpha=.2);ax.legend(fontsize=10,prop={"weight":"bold","size":10})
    fig.savefig(dest/'selection.png',dpi=180);plt.close(fig)
    if selection_only: return
    fig,axes=plt.subplots(2,1,figsize=(8,8),layout='constrained')
    budgets=['K1','K2','K3','storage_tight','write_tight']
    for method,label,ax in zip(['greedy','frequency'],['Жадный','Частотный'],axes):
        matrix=np.array([[next(s for s in scenarios if s['profile']==p and s['budget']['name']==budget)
            ['methods'][method]['train_gap_to_oracle_pct'] for budget in budgets] for p in profiles])
        im=ax.imshow(matrix,cmap='YlOrRd',aspect='auto',vmin=0)
        ax.set_xticks(range(5),['K1','K2','K3','Размер','Запись']);ax.set_yticks(range(4),['BAL','FIL','ANA','LIM'])
        ax.set_title(label+': отставание от обучающего минимума, %')
        for i in range(4):
            for j in range(5): ax.text(j,i,f'{matrix[i,j]:.1f}',ha='center',va='center',
                color='white' if matrix[i,j]>.6*max(matrix.max(),1) else 'black')
        fig.colorbar(im,ax=ax,label='%')
    fig.savefig(dest/'gaps.png',dpi=180);plt.close(fig)
    fig,axes=plt.subplots(2,2,figsize=(8,10),layout='constrained')
    ns=sorted(set(r['n'] for r in scaling))
    configs=['J0','JE','MG','MGI']
    for name in configs:
        rows=[next(r for r in scaling if r['n']==n and r['config']==name) for n in ns]
        axes[0,0].plot(ns,[r['weighted_ms']/1000 for r in rows],marker='o',label=name)
        axes[0,1].plot(ns,[next(x for x in scaling if x['n']==r['n'] and x['config']=='J0')['weighted_ms']/r['weighted_ms']
            for r in rows],marker='o',label=name)
        axes[1,0].plot(ns,[r['total_bytes']/1024**2 for r in rows],marker='o',label=name)
        axes[1,1].plot(ns,[sum(x['median_ms'] for x in r['writes'].values()) for r in rows],marker='o',label=name)
    axes[0,0].set(title='BAL: время чтения',ylabel='Взвешенное время, с')
    axes[0,1].set(title='Ускорение относительно J0',ylabel='Отношение времён')
    axes[1,0].set(title='Полный размер хранения',ylabel='МиБ')
    axes[1,1].set(title='Четыре пакета записи\n3 повтора, без COMMIT',ylabel='Сумма медиан, мс')
    for ax in axes.flat:
        ax.set_xticks(ns,['10 000','49 987']);ax.set_xlabel('Документов');ax.grid(axis='y',alpha=.2);ax.legend(fontsize=10)
    fig.savefig(dest/'scaling.png',dpi=180);plt.close(fig)
    print(dest)

if __name__=='__main__':main()
