import json
from pathlib import Path
import matplotlib
matplotlib.use('Agg')
import matplotlib.pyplot as plt
from .experiment import OUT

def main():
    results=json.loads((OUT/'summary.json').read_text(encoding='utf-8'))
    selection=json.loads((OUT/'selection.json').read_text(encoding='utf-8'))
    dest=OUT/'figures';dest.mkdir(exist_ok=True)
    labels=['J0','JE','MF','MM','MG','MFI','MMI','MGI']
    sizes=sorted(set(r['n'] for r in results))
    plt.rcParams.update({'font.family':'DejaVu Sans','font.size':12})
    fig,axs=plt.subplots(2,2,figsize=(8,10),layout='constrained')
    for size in sizes:
        ordered=[next(r for r in results if r['n']==size and r['config']==label) for label in labels]
        axs[0,0].plot(labels,[r['weighted_ms'] for r in ordered],marker='o',label=f'{size:,} документов')
        axs[0,1].plot(labels,[r['total_bytes']/1024**2 for r in ordered],marker='o',label=f'{size:,} документов')
    axs[0,0].set(title='Чтение: 30 повторов',ylabel='Взвешенное время, мс (лог.)',yscale='log')
    axs[0,1].set(title='Полный размер хранения',ylabel='МиБ')
    last=[next(r for r in results if r['n']==sizes[-1] and r['config']==label) for label in labels]
    operations={'insert':'Вставка','update_selected':'Выбранное поле',
        'update_other':'Другое поле','replace':'Замена документа'}
    for op,description in operations.items():
        axs[1,0].plot(labels,[r['writes'][op]['median_ms'] for r in last],marker='o',label=description)
    axs[1,0].set(title=f'Запись: {sizes[-1]:,} документов\n10 повторов, без COMMIT',ylabel='Медиана, мс / 100 изменений')
    base=next(r for r in last if r['config']=='J0')
    axs[1,1].bar(labels,[base['weighted_ms']/r['weighted_ms'] for r in last])
    axs[1,1].axhline(1,color='black',linewidth=.7)
    axs[1,1].set(title=f'Ускорение относительно J0\n{sizes[-1]:,} документов',ylabel='Отношение времён')
    for ax in axs.flat:
        ax.grid(axis='y',alpha=.2)
        if ax is not axs[1,1]: ax.legend(fontsize=10)
    fig.savefig(dest/'overview.png',dpi=180)
    plt.close(fig)
    fig,ax=plt.subplots(figsize=(7.5,5.5),layout='constrained')
    chosen=json.loads((OUT/'selection.json').read_text(encoding='utf-8'))['selected']
    for label in ['J0','JE','MG','MGI']:
        row=next(r for r in last if r['config']==label)
        names=list(row['queries'])
        median=[row['queries'][name]['median_ms'] for name in names]
        lower=[row['queries'][name]['median_ms']-row['queries'][name]['q1_ms'] for name in names]
        upper=[row['queries'][name]['q3_ms']-row['queries'][name]['median_ms'] for name in names]
        ax.errorbar(names,median,yerr=[lower,upper],marker='o',label=label,capsize=2)
    ax.set(yscale='log',ylabel='Медиана клиентского времени, мс (лог. шкала)',
        title=f'{sizes[-1]:,} документов, 30 повторов\nМедианы и межквартильные интервалы')
    ax.tick_params(axis='x',labelrotation=40);ax.grid(axis='y',alpha=.2);ax.legend()
    fig.savefig(dest/'queries.png',dpi=180);plt.close(fig)
    print(dest)

if __name__=='__main__': main()
