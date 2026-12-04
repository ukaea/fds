'use client';

import { useState } from 'react';
import useSWR from 'swr';
import Link from 'next/link';
import { Server, Activity, ArrowRight, Plus, X } from 'lucide-react';
import { fetcher, API_BASE } from '@/lib/api';
import { Facility } from '@/lib/types';

export default function FacilitiesPage() {
  const { data: facilities, error, isLoading, mutate } = useSWR<Facility[]>(`${API_BASE}/facilities/`, fetcher);
  const [showForm, setShowForm] = useState(false);
  const [formData, setFormData] = useState({ name: '', title: '', description: '' });
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [formError, setFormError] = useState('');

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setFormError('');
    setIsSubmitting(true);

    try {
      const response = await fetch(`${API_BASE}/facilities/`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ ...formData, title: formData.title || undefined }),
      });

      if (!response.ok) {
        const errorData = await response.json();
        throw new Error(errorData.detail || 'Failed to create facility');
      }

      // Reset form and refresh data
      setFormData({ name: '', title: '', description: '' });
      setShowForm(false);
      mutate(); // Refresh the facility list
    } catch (err) {
      setFormError(err instanceof Error ? err.message : 'An error occurred');
    } finally {
      setIsSubmitting(false);
    }
  };

  if (error) return <div className="p-8 text-destructive">Failed to load facilities</div>;
  if (isLoading) return <div className="container py-12 text-muted-foreground">Loading facilities...</div>;

  return (
    <div className="container mx-auto px-4 py-8">
      <div className="flex items-center justify-between mb-8">
        <div>
          <h1 className="text-3xl font-bold text-foreground mb-2">Facilities</h1>
          <p className="text-muted-foreground">Select a facility to browse its experiments, simulations and datasets.</p>
        </div>
        {facilities && facilities.length > 0 && (
          <button
            onClick={() => setShowForm(!showForm)}
            className="flex items-center gap-2 px-4 py-2 bg-muted hover:bg-accent text-foreground rounded-lg transition-colors"
          >
            {showForm ? <X className="w-4 h-4" /> : <Plus className="w-4 h-4" />}
            {showForm ? 'Cancel' : 'Add Facility'}
          </button>
        )}
      </div>

      {/* Registration Form */}
      {showForm && (
        <div className="card p-6 mb-8">
          <h2 className="text-xl font-semibold text-foreground mb-4">Register New Facility</h2>
          <form onSubmit={handleSubmit} className="space-y-4">
            <div>
              <label htmlFor="name" className="block text-sm font-medium text-foreground mb-2">
                Facility Name *
              </label>
              <input
                type="text"
                id="name"
                required
                value={formData.name}
                onChange={(e) => setFormData({ ...formData, name: e.target.value })}
                placeholder="e.g., mast, jet, iter"
                className="w-full px-4 py-2 bg-card/50 border border-border rounded-lg text-foreground placeholder-muted-foreground focus:outline-hidden focus:border-border transition-colors"
              />
              <p className="mt-1 text-xs text-muted-foreground">
                Used in URLs and stored lower-cased.
              </p>
            </div>
            <div>
              <label htmlFor="title" className="block text-sm font-medium text-foreground mb-2">
                Display Title
              </label>
              <input
                type="text"
                id="title"
                value={formData.title}
                onChange={(e) => setFormData({ ...formData, title: e.target.value })}
                placeholder="e.g., MAST Upgrade"
                className="w-full px-4 py-2 bg-card/50 border border-border rounded-lg text-foreground placeholder-muted-foreground focus:outline-hidden focus:border-border transition-colors"
              />
            </div>
            <div>
              <label htmlFor="description" className="block text-sm font-medium text-foreground mb-2">
                Description
              </label>
              <textarea
                id="description"
                value={formData.description}
                onChange={(e) => setFormData({ ...formData, description: e.target.value })}
                placeholder="Brief description of the facility..."
                rows={3}
                className="w-full px-4 py-2 bg-card/50 border border-border rounded-lg text-foreground placeholder-muted-foreground focus:outline-hidden focus:border-border transition-colors resize-none"
              />
            </div>
            {formError && (
              <div className="p-3 bg-destructive/10 border border-destructive/40 rounded-lg text-destructive text-sm">
                {formError}
              </div>
            )}
            <div className="flex gap-3">
              <button
                type="submit"
                disabled={isSubmitting}
                className="px-6 py-2 bg-muted hover:bg-accent disabled:bg-muted disabled:cursor-not-allowed text-foreground rounded-lg transition-colors"
              >
                {isSubmitting ? 'Creating...' : 'Create Facility'}
              </button>
              <button
                type="button"
                onClick={() => {
                  setShowForm(false);
                  setFormData({ name: '', title: '', description: '' });
                  setFormError('');
                }}
                className="px-6 py-2 bg-muted hover:bg-accent text-foreground rounded-lg transition-colors"
              >
                Cancel
              </button>
            </div>
          </form>
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-6">
        {facilities?.map((facility) => (
          <Link
            key={facility.name}
            href={`/facilities/${facility.name}`}
            className="card group overflow-hidden block"
          >
            <div className="p-6 relative">
              <div className="absolute top-0 right-0 p-6 opacity-10 group-hover:opacity-20 transition-opacity">
                <Server className="w-24 h-24" />
              </div>

              <div className="flex items-center gap-3 mb-4">
                <div className="bg-muted p-2 rounded-lg text-foreground">
                  <Activity className="w-5 h-5" />
                </div>
                <h2 className="text-xl font-bold">{facility.title || facility.name}</h2>
              </div>

              <p className="text-muted-foreground mb-6 line-clamp-2">
                {facility.description || "No description available for this facility."}
              </p>

              <div className="flex items-center text-sm font-medium text-primary group-hover:text-foreground transition-colors">
                Browse Data <ArrowRight className="w-4 h-4 ml-2 group-hover:translate-x-1 transition-transform" />
              </div>
            </div>
            <div className="h-1 w-full bg-gradient-to-r from-muted to-muted transform scale-x-0 group-hover:scale-x-100 transition-transform origin-left" />
          </Link>
        ))}

        {!facilities || facilities.length === 0 && (
           <div className="col-span-full">
             {/* Empty state - only show when form is not active */}
             {!showForm && (
               <div className="text-center py-16 bg-muted/30 rounded-lg border border-dashed border-border">
                 <div className="flex flex-col items-center gap-4 max-w-md mx-auto">
                   <div className="bg-muted/50 p-4 rounded-full">
                     <Server className="w-12 h-12 text-muted-foreground" />
                   </div>
                   <div>
                     <h3 className="text-xl font-semibold text-foreground mb-2">No Facilities Registered Yet</h3>
                     <p className="text-muted-foreground mb-6">
                       Get started by registering your first facility. A facility is whatever holds your experiments: a tokamak, a test rig, a materials test facility.
                     </p>
                   </div>
                   <button
                     onClick={() => setShowForm(true)}
                     className="flex items-center gap-2 px-6 py-3 bg-muted hover:bg-accent text-foreground rounded-lg transition-colors font-medium"
                   >
                     <Plus className="w-5 h-5" />
                     Register First Facility
                   </button>
                 </div>
               </div>
             )}
           </div>
        )}
      </div>
    </div>
  );
}
